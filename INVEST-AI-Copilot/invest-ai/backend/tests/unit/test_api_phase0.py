from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.api import health
from app.main import create_app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(), raise_server_exceptions=False) as c:
        yield c


def test_live(client: TestClient) -> None:
    r = client.get("/api/v1/health/live")
    assert r.status_code == 200
    assert r.json() == {"status": "alive"}
    assert r.headers["X-Correlation-ID"]


def test_ready_ok_when_required_dependencies_ok(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(health, "_check_database", lambda: health.CheckResult(status="ok"))
    monkeypatch.setattr(health, "_check_redis", lambda: health.CheckResult(status="ok"))
    monkeypatch.setattr(
        health,
        "_check_ollama",
        lambda: health.CheckResult(status="degraded", detail="modelos ausentes", required=False),
    )
    monkeypatch.setattr(
        health,
        "_check_worker_heartbeat",
        lambda: health.CheckResult(status="unknown", required=False),
    )
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ready"
    assert body["checks"]["ollama"]["status"] == "degraded"


def test_ready_503_when_database_down(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom() -> health.CheckResult:
        raise ConnectionError("db down")

    monkeypatch.setattr(health, "_check_database", boom)
    monkeypatch.setattr(health, "_check_redis", lambda: health.CheckResult(status="ok"))
    monkeypatch.setattr(health, "_check_ollama", lambda: health.CheckResult(status="ok"))
    monkeypatch.setattr(health, "_check_worker_heartbeat", lambda: health.CheckResult(status="ok"))
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 503
    assert r.json()["status"] == "not_ready"
    assert r.json()["checks"]["database"]["status"] == "fail"
    # Não vaza a mensagem da exceção, apenas o tipo.
    assert r.json()["checks"]["database"]["detail"] == "ConnectionError"


def test_ollama_failure_is_degraded_not_blocking(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom() -> health.CheckResult:
        raise ConnectionError("no ollama")

    monkeypatch.setattr(health, "_check_database", lambda: health.CheckResult(status="ok"))
    monkeypatch.setattr(health, "_check_redis", lambda: health.CheckResult(status="ok"))
    monkeypatch.setattr(health, "_check_ollama", boom)
    monkeypatch.setattr(health, "_check_worker_heartbeat", boom)
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 200
    assert r.json()["checks"]["ollama"]["status"] == "degraded"


def test_system_status_demo_without_token(client: TestClient) -> None:
    r = client.get("/api/v1/system/status")
    assert r.status_code == 200
    body = r.json()
    assert body["trading_mode"] == "PAPER"
    assert body["live_trading_enabled"] is False
    assert body["data_source_mode"] == "DEMO"
    assert body["banner"]["level"] == "DEMO"
    assert "DEMO" in body["banner"]["text"]
    assert body["safeguards"] == {
        "llm_can_place_orders": False,
        "broker_integration_enabled": False,
        "real_money_enabled": False,
    }


def test_system_status_paper_with_token(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core import config

    monkeypatch.setenv("BRAPI_TOKEN", "tok-for-test")
    config.get_settings.cache_clear()
    with TestClient(create_app()) as c:
        body = c.get("/api/v1/system/status").json()
    assert body["data_source_mode"] == "PROVIDER"
    assert body["banner"]["level"] == "PAPER"
    assert "tok-for-test" not in str(body)


def test_unknown_route_uses_standard_error_envelope(client: TestClient) -> None:
    r = client.get("/api/v1/nao-existe", headers={"X-Correlation-ID": "abc-12345678"})
    assert r.status_code == 404
    body = r.json()
    assert body["code"] == "HTTP_404"
    assert body["correlation_id"] == "abc-12345678"


def test_invalid_correlation_id_is_replaced(client: TestClient) -> None:
    r = client.get("/api/v1/health/live", headers={"X-Correlation-ID": "bad id\r\n"})
    assert r.headers["X-Correlation-ID"] != "bad id"
