"""Health live/ready (spec 16 e 18).

Readiness bloqueia (503) quando PostgreSQL ou Redis falham. Ollama e o heartbeat do
worker são informativos: sem Ollama a análise numérica continua (spec 9.1).
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import timedelta
from typing import Literal

import httpx
from fastapi import APIRouter, Response
from pydantic import BaseModel
from sqlalchemy import text

from app.core.config import get_settings
from app.core.db import get_engine
from app.core.heartbeat import get_redis, read_heartbeat
from app.core.time import utc_now

router = APIRouter(prefix="/health", tags=["health"])

CheckStatus = Literal["ok", "fail", "degraded", "unknown"]


class CheckResult(BaseModel):
    status: CheckStatus
    latency_ms: float | None = None
    detail: str | None = None
    required: bool = True


class ReadinessResponse(BaseModel):
    status: Literal["ready", "not_ready"]
    checks: dict[str, CheckResult]


class LiveResponse(BaseModel):
    status: Literal["alive"]


def _timed(name: str, fn: Callable[[], CheckResult]) -> CheckResult:
    start = time.perf_counter()
    try:
        result = fn()
    except Exception as exc:
        return CheckResult(status="fail", detail=type(exc).__name__)
    result.latency_ms = round((time.perf_counter() - start) * 1000, 2)
    return result


def _check_database() -> CheckResult:
    with get_engine().connect() as conn:
        conn.execute(text("SELECT 1"))
        has_vector = conn.execute(
            text("SELECT 1 FROM pg_extension WHERE extname = 'vector'")
        ).first()
    if has_vector is None:
        return CheckResult(status="fail", detail="extensão pgvector ausente (rode as migrações)")
    return CheckResult(status="ok")


def _check_redis() -> CheckResult:
    get_redis().ping()
    return CheckResult(status="ok")


def _check_ollama() -> CheckResult:
    settings = get_settings()
    response = httpx.get(f"{settings.ollama_base_url}/api/tags", timeout=3.0)
    response.raise_for_status()
    installed = {m.get("name") for m in response.json().get("models", [])}
    missing = [
        m for m in (settings.ollama_chat_model, settings.ollama_embed_model) if m not in installed
    ]
    if missing:
        return CheckResult(
            status="degraded",
            detail="modelos ausentes: " + ", ".join(missing),
            required=False,
        )
    return CheckResult(status="ok", required=False)


def _check_worker_heartbeat() -> CheckResult:
    beat = read_heartbeat()
    if beat is None:
        return CheckResult(status="unknown", detail="sem heartbeat do worker", required=False)
    if utc_now() - beat > timedelta(minutes=3):
        return CheckResult(status="degraded", detail="heartbeat atrasado", required=False)
    return CheckResult(status="ok", required=False)


@router.get("/live", response_model=LiveResponse)
def live() -> LiveResponse:
    return LiveResponse(status="alive")


@router.get("/ready", response_model=ReadinessResponse)
def ready(response: Response) -> ReadinessResponse:
    checks = {
        "database": _timed("database", _check_database),
        "redis": _timed("redis", _check_redis),
        "ollama": _timed("ollama", _check_ollama),
        "worker_heartbeat": _timed("worker_heartbeat", _check_worker_heartbeat),
    }
    for name in ("ollama", "worker_heartbeat"):
        checks[name].required = False
        if checks[name].status == "fail":
            checks[name].status = "degraded"
    blocking = any(c.required and c.status != "ok" for c in checks.values())
    if blocking:
        response.status_code = 503
    return ReadinessResponse(status="not_ready" if blocking else "ready", checks=checks)
