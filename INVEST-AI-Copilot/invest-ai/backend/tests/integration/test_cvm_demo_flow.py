from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.market import Filing, Instrument, Issuer, MarketBar, QuoteSnapshot
from app.demo.fixtures import seed_demo
from app.ingestion.jobs import IngestionJobs
from app.ingestion.raw_store import RawStore
from app.ingestion.service import IngestionService
from app.main import create_app
from tests.contracts.test_cvm_contract import CADASTRO, DFP_INDEX, FCA, zip_bytes
from tests.integration.conftest import NOW

pytestmark = pytest.mark.integration

Factory = Callable[..., tuple[IngestionJobs, list[httpx.Request]]]


def cvm_handler(req: httpx.Request) -> httpx.Response:
    path = req.url.path
    if path.endswith("cad_cia_aberta.csv"):
        return httpx.Response(200, content=CADASTRO.encode("latin-1"))
    if "/FCA/" in path:
        return httpx.Response(
            200, content=zip_bytes({"fca_cia_aberta_valor_mobiliario_2026.csv": FCA})
        )
    if "/DFP/" in path:
        return httpx.Response(200, content=zip_bytes({"dfp_cia_aberta_2025.csv": DFP_INDEX}))
    return httpx.Response(404)


def test_cvm_issuers_listings_and_filings_are_idempotent_and_pit(
    session: Session, make_jobs: Factory
) -> None:
    jobs, _ = make_jobs(cvm_handler)
    assert jobs.sync_cvm_issuers().stats.inserted == 1
    assert jobs.sync_cvm_issuers().stats.unchanged == 1

    listings = jobs.sync_cvm_listings(2026)
    assert listings.status == "SUCCEEDED" and listings.stats.inserted == 2
    assert jobs.sync_cvm_listings(2026).stats.inserted == 0
    issuer = session.scalars(select(Issuer)).one()
    instruments = {i.ticker: i for i in session.scalars(select(Instrument))}
    assert set(instruments) == {"DEMO3", "DEMO4"}
    assert all(i.issuer_id == issuer.id for i in instruments.values())
    assert instruments["DEMO4"].is_active is False

    first = jobs.sync_cvm_filings(2025, "DFP")
    assert first.stats.inserted == 2
    assert jobs.sync_cvm_filings(2025, "DFP").stats.inserted == 0
    filing = session.scalars(select(Filing).where(Filing.version == 1)).one()
    # DT_RECEB só tem a data: disponível a partir do início do dia seguinte em São Paulo.
    assert filing.available_at == datetime(2026, 3, 11, 3, 0, tzinfo=UTC)
    assert filing.availability_basis == "NEXT_DAY_START_SP"
    assert filing.available_at > filing.published_at
    assert session.scalar(select(func.count()).select_from(Filing)) == 2


def test_filing_for_unknown_issuer_is_rejected(session: Session, make_jobs: Factory) -> None:
    jobs, _ = make_jobs(cvm_handler)
    result = jobs.sync_cvm_filings(2025, "DFP")  # sem cadastro prévio
    assert result.stats.inserted == 0 and result.stats.rejected >= 2
    assert session.scalar(select(func.count()).select_from(Filing)) == 0


def test_cvm_failure_fails_run_and_raises(session: Session, make_jobs: Factory) -> None:
    from app.db.models.market import IngestionRun
    from app.providers.base import RetriableError

    jobs, _ = make_jobs(lambda _r: httpx.Response(503))
    with pytest.raises(RetriableError):
        jobs.sync_cvm_issuers()
    assert session.scalars(select(IngestionRun)).one().status == "FAILED"


def test_demo_seed_is_flagged_idempotent_and_coherent(session: Session, tmp_path) -> None:  # type: ignore[no-untyped-def]
    service = IngestionService(session, RawStore(tmp_path / "raw"), clock=lambda: NOW)
    first = seed_demo(service, anchor=date(2026, 12, 11))
    second = seed_demo(service, anchor=date(2026, 12, 11))
    assert first.inserted == 2 * 260 + 2 and second.inserted == 0
    assert all(i.is_demo and i.source == "DEMO" for i in session.scalars(select(Instrument)))
    bars = list(session.scalars(select(MarketBar)))
    assert bars and all(b.is_demo and b.provider == "DEMO" for b in bars)
    assert all(b.quality_status == "VALID" for b in bars)
    assert all(b.high >= max(b.open, b.close) and b.low <= min(b.open, b.close) for b in bars)  # type: ignore[type-var]
    assert all(isinstance(b.close, Decimal) for b in bars)
    assert (
        session.scalar(select(func.count()).select_from(QuoteSnapshot).where(QuoteSnapshot.is_demo))
        == 2
    )

    with TestClient(create_app()) as client:
        listing = client.get("/api/v1/instruments", params={"search": "DEMO"}).json()
        item = next(i for i in listing["items"] if i["ticker"] == "DEMO3")
        assert item["is_demo"] is True and item["is_tracked"] is True
        body = client.get(
            f"/api/v1/market/{item['id']}/bars",
            params={"as_of": "2026-12-12T00:00:00Z", "limit": 50},
        ).json()
        one = client.get(f"/api/v1/instruments/{item['id']}")
    assert body["is_demo"] is True and body["providers"] == ["DEMO"]
    assert len(body["bars"]) == 50 and "sintéticos" in body["license_scope"]
    assert one.status_code == 200 and one.json()["ticker"] == "DEMO3"
