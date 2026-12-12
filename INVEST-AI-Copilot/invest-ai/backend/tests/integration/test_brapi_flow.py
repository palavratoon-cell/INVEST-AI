from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.market import (
    DataQualityIssue,
    IngestionDeadLetter,
    IngestionRun,
    Instrument,
    MarketBar,
    QuoteSnapshot,
    RawObject,
)
from app.ingestion.jobs import IngestionJobs
from app.main import create_app
from app.market import queries
from tests.integration.conftest import (
    NOW,
    historical_payload,
    json_response,
    quote_payload,
)

pytestmark = pytest.mark.integration

D9, D10, D11 = date(2026, 12, 9), date(2026, 12, 10), date(2026, 12, 11)
ROWS = [
    (D9, 10.0, 10.5, 9.8, 10.2, 1000),
    (D10, 10.2, 10.9, 10.1, 10.5, 2000),
    (D11, 10.5, 11.0, 10.4, 10.8, 3000),
]
Factory = Callable[..., tuple[IngestionJobs, list[httpx.Request]]]


def bars_handler(rows: list[tuple[date, float, float, float, float, int]]):  # type: ignore[no-untyped-def]
    return lambda _req: json_response(historical_payload("DEMO3", rows))


def count(session: Session, model: type) -> int:
    return session.scalar(select(func.count()).select_from(model)) or 0


def test_bars_ingestion_is_idempotent(session: Session, make_jobs: Factory) -> None:
    jobs, _ = make_jobs(bars_handler(ROWS))
    first = jobs.ingest_brapi_bars(["DEMO3"], D9, D11)
    assert first.status == "SUCCEEDED" and first.stats.inserted == 3
    second = jobs.ingest_brapi_bars(["DEMO3"], D9, D11)
    assert second.status == "SUCCEEDED"
    assert second.stats.inserted == 0 and second.stats.unchanged == 3
    assert count(session, MarketBar) == 3
    assert count(session, RawObject) == 1  # mesmo corpo → mesmo objeto bruto (hash)
    assert count(session, IngestionRun) == 2


def test_point_in_time_availability_and_revisions(session: Session, make_jobs: Factory) -> None:
    jobs, _ = make_jobs(bars_handler(ROWS))
    jobs.ingest_brapi_bars(["DEMO3"], D9, D11)
    bars = {b.bar_date: b for b in session.scalars(select(MarketBar))}
    # Capturado ao vivo (antes de event_time+12h): disponível no instante da captura.
    assert bars[D11].available_at == NOW and bars[D11].availability_basis == "OBSERVED"
    # Histórico (capturado muito depois): aproximação conservadora event_time + lag.
    assert bars[D9].availability_basis == "ESTIMATED_LAG"
    assert bars[D9].available_at == datetime(2026, 12, 10, 9, 0, tzinfo=UTC)
    assert all(b.available_at >= b.event_time for b in bars.values())

    corrected = [(D10, 10.2, 10.9, 10.1, 10.55, 2000) if r[0] == D10 else r for r in ROWS]
    later = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)
    jobs2, _ = make_jobs(bars_handler(corrected), clock=later)
    result = jobs2.ingest_brapi_bars(["DEMO3"], D9, D11)
    assert result.stats.inserted == 1 and result.stats.revisions == 1

    instrument = session.scalars(select(Instrument)).one()
    before = queries.select_bars_as_of(
        session,
        instrument.id,
        interval="1d",
        as_of=NOW,
        start=None,
        end=None,
        provider=None,
        limit=50,
    )[0]
    after = queries.select_bars_as_of(
        session,
        instrument.id,
        interval="1d",
        as_of=later,
        start=None,
        end=None,
        provider=None,
        limit=50,
    )[0]
    close_before = {b.bar_date: (b.close, b.revision) for b in before}
    close_after = {b.bar_date: (b.close, b.revision) for b in after}
    assert close_before[D10] == (Decimal("10.50000000"), 1)  # não "vê" a correção futura
    assert close_after[D10] == (Decimal("10.55000000"), 2)
    rev2 = session.scalars(select(MarketBar).where(MarketBar.revision == 2)).one()
    assert rev2.available_at == later and rev2.availability_basis == "OBSERVED_REVISION"
    assert count(session, MarketBar) == 4  # a versão original nunca é apagada


def test_invalid_bar_is_stored_flagged_and_excluded_from_api(
    session: Session, make_jobs: Factory
) -> None:
    rows = [ROWS[0], (D10, 10.2, 9.0, 10.1, 10.5, 2000), ROWS[2]]  # máxima < mínima
    jobs, _ = make_jobs(bars_handler(rows))
    result = jobs.ingest_brapi_bars(["DEMO3"], D9, D11)
    assert result.stats.rejected == 1
    bad = session.scalars(select(MarketBar).where(MarketBar.bar_date == D10)).one()
    assert bad.quality_status == "INVALID" and "OHLC_INCOHERENT" in bad.quality_flags
    assert (
        session.scalar(
            select(func.count())
            .select_from(DataQualityIssue)
            .where(DataQualityIssue.rule_code == "OHLC_INCOHERENT")
        )
        == 1
    )

    instrument = session.scalars(select(Instrument)).one()
    with TestClient(create_app()) as client:
        body = client.get(
            f"/api/v1/market/{instrument.id}/bars", params={"as_of": "2026-12-12T00:00:00Z"}
        ).json()
    assert [b["date"] for b in body["bars"]] == ["2026-12-09", "2026-12-11"]
    assert body["excluded_invalid"] == 1


def test_scale_jump_is_flagged_suspect_not_dropped(session: Session, make_jobs: Factory) -> None:
    rows = [ROWS[0], (D10, 1020.0, 1090.0, 1010.0, 1050.0, 2000)]
    jobs, _ = make_jobs(bars_handler(rows))
    jobs.ingest_brapi_bars(["DEMO3"], D9, D10)
    bar = session.scalars(select(MarketBar).where(MarketBar.bar_date == D10)).one()
    assert bar.quality_status == "SUSPECT" and "SCALE_JUMP" in bar.quality_flags


def test_duplicate_dates_in_payload_keep_last_and_report(
    session: Session, make_jobs: Factory
) -> None:
    rows = [ROWS[0], ROWS[0][:4] + (10.3, 1000), ROWS[1]]  # type: ignore[list-item]
    jobs, _ = make_jobs(bars_handler(rows))
    jobs.ingest_brapi_bars(["DEMO3"], D9, D10)
    assert count(session, MarketBar) == 2
    assert (
        session.scalar(
            select(func.count())
            .select_from(DataQualityIssue)
            .where(DataQualityIssue.rule_code == "DUPLICATE_IN_PAYLOAD")
        )
        == 1
    )


def test_provider_503_marks_run_failed_without_inserting(
    session: Session, make_jobs: Factory
) -> None:
    jobs, calls = make_jobs(lambda _r: httpx.Response(503))
    result = jobs.ingest_brapi_bars(["DEMO3"], D9, D11)
    assert result.status == "FAILED"
    assert count(session, MarketBar) == 0
    run = session.scalars(select(IngestionRun)).one()
    assert run.status == "FAILED" and "DEMO3" in run.checkpoint["failed"]
    assert len(calls) == 4  # tentativas limitadas (max_attempts)


def test_partial_when_one_ticker_fails(session: Session, make_jobs: Factory) -> None:
    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.params["symbols"] == "DEMO4":
            return httpx.Response(404)
        return json_response(historical_payload("DEMO3", ROWS))

    jobs, _ = make_jobs(handler)
    result = jobs.ingest_brapi_bars(["DEMO3", "DEMO4"], D9, D11)
    assert result.status == "PARTIAL"
    run = session.scalars(select(IngestionRun)).one()
    assert run.checkpoint["completed"] == ["DEMO3"] and "DEMO4" in run.checkpoint["failed"]


def test_rate_limit_then_success(session: Session, make_jobs: Factory) -> None:
    state = {"n": 0}

    def handler(_req: httpx.Request) -> httpx.Response:
        state["n"] += 1
        if state["n"] == 1:
            return httpx.Response(429, headers={"Retry-After": "1"})
        return json_response(historical_payload("DEMO3", ROWS))

    jobs, calls = make_jobs(handler)
    assert jobs.ingest_brapi_bars(["DEMO3"], D9, D11).status == "SUCCEEDED"
    assert len(calls) == 2


def test_contract_violation_inserts_nothing(session: Session, make_jobs: Factory) -> None:
    jobs, _ = make_jobs(lambda _r: json_response({"unexpected": True}))
    result = jobs.ingest_brapi_bars(["DEMO3"], D9, D11)
    assert result.status == "FAILED" and count(session, MarketBar) == 0


def test_without_token_run_is_skipped_and_no_network(session: Session, make_jobs: Factory) -> None:
    jobs, calls = make_jobs(bars_handler(ROWS), token=None)
    result = jobs.ingest_brapi_bars(["DEMO3"], D9, D11)
    assert result.status == "SKIPPED" and "BRAPI_TOKEN" in (result.message or "")
    assert calls == [] and count(session, MarketBar) == 0
    assert session.scalars(select(IngestionRun)).one().status == "SKIPPED"


def test_quotes_ingest_idempotent_with_delay(session: Session, make_jobs: Factory) -> None:
    jobs, _ = make_jobs(
        lambda _r: json_response(quote_payload("DEMO3", 10.8, "2026-12-11T21:00:00.000Z"))
    )
    first = jobs.ingest_brapi_quotes(["DEMO3"])
    second = jobs.ingest_brapi_quotes(["DEMO3"])
    assert first.stats.inserted == 1 and second.stats.unchanged == 1
    quote = session.scalars(select(QuoteSnapshot)).one()
    assert quote.delay_seconds == 3600 and quote.quality_status == "VALID"
    assert quote.available_at == NOW

    instrument = session.scalars(select(Instrument)).one()
    with TestClient(create_app()) as client:
        body = client.get(f"/api/v1/market/{instrument.id}/quote").json()
    assert body["price"] == "10.80000000" and body["provider"] == "BRAPI"
    assert body["ingestion_delay_seconds"] == 3600
    assert body["is_demo"] is False and body["license_scope"]


def test_future_quote_is_invalid_and_hidden(session: Session, make_jobs: Factory) -> None:
    jobs, _ = make_jobs(
        lambda _r: json_response(quote_payload("DEMO3", 10.8, "2026-12-13T21:00:00.000Z"))
    )
    jobs.ingest_brapi_quotes(["DEMO3"])
    assert session.scalars(select(QuoteSnapshot)).one().quality_status == "INVALID"
    instrument = session.scalars(select(Instrument)).one()
    with TestClient(create_app()) as client:
        r = client.get(f"/api/v1/market/{instrument.id}/quote")
    assert r.status_code == 404 and r.json()["code"] == "NO_DATA"


def test_api_envelope_strings_freshness_and_as_of_rules(
    session: Session, make_jobs: Factory
) -> None:
    jobs, _ = make_jobs(bars_handler(ROWS))
    jobs.ingest_brapi_bars(["DEMO3"], D9, D11)
    instrument = session.scalars(select(Instrument)).one()
    base = f"/api/v1/market/{instrument.id}/bars"
    with TestClient(create_app()) as client:
        body = client.get(base, params={"as_of": "2026-12-12T00:00:00Z"}).json()
        assert body["ticker"] == "DEMO3" and body["providers"] == ["BRAPI"]
        assert body["freshness"] == {"status": "FRESH", "age_days": 0, "max_age_days": 4}
        assert body["data_source_mode"] == "DEMO"  # sem BRAPI_TOKEN no ambiente de teste
        assert isinstance(body["bars"][0]["close"], str)
        assert body["bars"][-1]["close"] == "10.80000000"
        assert body["price_basis_note"]  # BRAPI sem includeRaw: base de preço não especificada
        assert body["delay_seconds"] == 3 * 3600  # fechamento 21:00Z → as_of 00:00Z
        assert "BRAPI" in body["license_scope"]

        early = client.get(base, params={"as_of": "2026-12-10T00:00:00Z"}).json()
        assert early["bars"] == [] and early["freshness"]["status"] == "EMPTY"

        r = client.get(base, params={"as_of": "2026-12-12T00:00:00"})
        assert r.status_code == 422 and r.json()["code"] == "AS_OF_NAIVE"
        r = client.get(base, params={"as_of": "2999-01-01T00:00:00Z"})
        assert r.status_code == 422 and r.json()["code"] == "AS_OF_FUTURE"
        r = client.get(base, params={"start": "2026-12-11", "end": "2026-12-01"})
        assert r.status_code == 422 and r.json()["code"] == "INVALID_RANGE"
        missing = client.get("/api/v1/market/00000000-0000-0000-0000-000000000000/bars")
        assert missing.status_code == 404 and missing.json()["code"] == "INSTRUMENT_NOT_FOUND"
        assert client.get("/api/v1/market/not-a-uuid/bars").status_code == 422


def test_stale_data_is_flagged(session: Session, make_jobs: Factory) -> None:
    old = datetime(2026, 11, 3, 22, 0, tzinfo=UTC)
    rows = [
        (date(2026, 11, 2), 10.0, 10.5, 9.8, 10.2, 1000),
        (date(2026, 11, 3), 10.2, 10.9, 10.1, 10.5, 900),
    ]
    jobs, _ = make_jobs(bars_handler(rows), clock=old)
    jobs.ingest_brapi_bars(["DEMO3"], date(2026, 11, 2), date(2026, 11, 3))
    instrument = session.scalars(select(Instrument)).one()
    with TestClient(create_app()) as client:
        body = client.get(
            f"/api/v1/market/{instrument.id}/bars", params={"as_of": "2026-12-11T12:00:00Z"}
        ).json()
        listing = client.get("/api/v1/instruments", params={"search": "demo"}).json()
    assert body["freshness"]["status"] == "STALE" and body["freshness"]["age_days"] == 38
    assert listing["total"] == 1 and listing["items"][0]["last_bar_date"] == "2026-11-03"


def test_dead_letters_and_data_health(session: Session, make_jobs: Factory) -> None:
    jobs, _ = make_jobs(lambda _r: httpx.Response(503))
    jobs.ingest_brapi_bars(["DEMO3"], D9, D11)
    jobs.record_dead_letter("ingest.brapi_eod_daily", {"tickers": ["DEMO3"]}, "ProviderError: x")
    assert count(session, IngestionDeadLetter) == 1
    with TestClient(create_app()) as client:
        body = client.get("/api/v1/data-health").json()
    brapi = next(p for p in body["providers"] if p["provider"] == "BRAPI")
    assert brapi["last_run"]["status"] == "FAILED" and brapi["failed_runs_24h"] == 1
    assert brapi["configured"] is False  # sem token no ambiente de teste
    assert body["dead_letters"] == 1 and body["data_source_mode"] == "DEMO"
    assert set(body["issues_last_7d"]) == {"ERROR", "WARNING", "INFO"}
