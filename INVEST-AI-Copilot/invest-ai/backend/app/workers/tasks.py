from __future__ import annotations

import logging
from datetime import timedelta
from typing import Any

from sqlalchemy import select

from app.core.config import get_settings
from app.core.db import get_session_factory
from app.core.heartbeat import write_heartbeat
from app.core.time import SAO_PAULO, utc_now
from app.db.models.market import Instrument
from app.ingestion.factory import build_jobs
from app.providers.base import ProviderAuthError, ProviderError
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

MAX_RETRIES = 3


@celery_app.task(name="system.heartbeat")  # type: ignore[untyped-decorator]
def heartbeat() -> str:
    """Prova de vida ponta a ponta: Beat → Redis → worker → Redis → readiness."""
    return write_heartbeat().isoformat()


def _run_ingestion(
    task: Any, name: str, payload: dict[str, Any], fn_name: str, *fn_args: Any
) -> dict[str, Any]:
    """Executa um job de ingestão; erros transitórios são retentados e, esgotados, vão à DLQ."""
    settings = get_settings()
    with get_session_factory()() as session:
        jobs, client = build_jobs(session, settings)
        try:
            result = getattr(jobs, fn_name)(*fn_args)
            return {
                "run_id": str(result.run_id),
                "status": result.status,
                "inserted": result.stats.inserted,
            }
        except ProviderAuthError as exc:
            # Credencial/plano: retry não ajuda; vai direto à DLQ para revisão humana.
            jobs.record_dead_letter(name, payload, f"{type(exc).__name__}: {exc}")
            return {"status": "DEAD_LETTER", "error": type(exc).__name__}
        except ProviderError as exc:
            if task.request.retries >= MAX_RETRIES:
                jobs.record_dead_letter(name, payload, f"{type(exc).__name__}: {exc}")
                return {"status": "DEAD_LETTER", "error": type(exc).__name__}
            raise task.retry(exc=exc, countdown=60 * (2**task.request.retries)) from exc
        finally:
            client.close()


@celery_app.task(bind=True, name="ingest.brapi_eod_daily")  # type: ignore[untyped-decorator]
def brapi_eod_daily(self: Any) -> dict[str, Any]:
    """Cotação + últimos dias de candles dos instrumentos rastreados (EOD, após o fechamento)."""
    settings = get_settings()
    if settings.data_source_mode.value != "PROVIDER":
        return {"status": "SKIPPED", "reason": "BRAPI_TOKEN ausente (modo DEMO)"}
    with get_session_factory()() as session:
        tickers = list(
            session.scalars(
                select(Instrument.ticker).where(
                    Instrument.is_tracked.is_(True), Instrument.is_demo.is_(False)
                )
            )
        )
    if not tickers:
        return {"status": "SKIPPED", "reason": "nenhum instrumento rastreado"}
    today = utc_now().astimezone(SAO_PAULO).date()
    payload = {"tickers": tickers}
    bars = _run_ingestion(
        self,
        "ingest.brapi_eod_daily",
        payload,
        "ingest_brapi_bars",
        tickers,
        today - timedelta(days=10),
        today,
    )
    quotes = _run_ingestion(self, "ingest.brapi_quotes", payload, "ingest_brapi_quotes", tickers)
    return {"bars": bars, "quotes": quotes}


@celery_app.task(bind=True, name="ingest.cvm_daily")  # type: ignore[untyped-decorator]
def cvm_daily(self: Any) -> dict[str, Any]:
    today = utc_now().astimezone(SAO_PAULO).date()
    out: dict[str, Any] = {}
    out["issuers"] = _run_ingestion(self, "ingest.cvm_issuers", {}, "sync_cvm_issuers")
    out["listings"] = _run_ingestion(
        self, "ingest.cvm_listings", {"year": today.year}, "sync_cvm_listings", today.year
    )
    for category in ("DFP", "ITR"):
        out[category.lower()] = _run_ingestion(
            self,
            f"ingest.cvm_{category.lower()}",
            {"year": today.year},
            "sync_cvm_filings",
            today.year,
            category,
        )
    return out
