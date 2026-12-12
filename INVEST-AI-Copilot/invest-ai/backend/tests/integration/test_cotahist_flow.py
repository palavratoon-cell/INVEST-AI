from __future__ import annotations

from collections.abc import Callable
from datetime import date
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models.market import (
    DataQualityIssue,
    IngestionRun,
    Instrument,
    MarketBar,
    TickerHistory,
)
from app.ingestion.jobs import IngestionJobs
from app.main import create_app
from app.providers.base import ContractError
from tests.integration.conftest import historical_payload, json_response
from tests.unit.test_cotahist import build_file, cotahist_line, header, trailer

pytestmark = pytest.mark.integration

Factory = Callable[..., tuple[IngestionJobs, list[httpx.Request]]]


def write_cotahist(path: Path, records: list[str]) -> Path:
    path.write_bytes(("\r\n".join(build_file(records)) + "\r\n").encode("latin-1"))
    return path


def test_cotahist_import_is_idempotent_and_keeps_raw_prices(
    session: Session, make_jobs: Factory, tmp_path: Path
) -> None:
    f = write_cotahist(
        tmp_path / "COTAHIST_A2026.TXT",
        [
            cotahist_line(day="20261209", ticker="DEMO3", c=2550),
            cotahist_line(day="20261210", ticker="DEMO3", c=2600),
            cotahist_line(day="20261210", ticker="DEMO4", isin="BRDEMOACNPR0", especi="PN"),
            cotahist_line(day="20261210", ticker="DEMO3F", tpmerc="020"),  # fracionário: filtrado
        ],
    )
    jobs, _ = make_jobs(lambda _r: httpx.Response(500))
    first = jobs.import_cotahist(f)
    assert first.status == "SUCCEEDED" and first.stats.inserted == 3
    second = jobs.import_cotahist(f)
    assert second.stats.inserted == 0 and second.stats.unchanged == 3
    assert session.scalar(select(func.count()).select_from(MarketBar)) == 3
    bar = session.scalars(select(MarketBar).where(MarketBar.close > 25.9)).one()
    assert bar.price_basis == "RAW" and bar.provider == "B3_COTAHIST"
    run = session.scalars(select(IngestionRun).order_by(IngestionRun.started_at)).first()
    assert run is not None and run.checkpoint["filtered_out"] == 1
    assert run.checkpoint["sha256"] and run.checkpoint["reference_year"] == 2026


def test_ticker_rename_keeps_one_instrument_by_isin(
    session: Session, make_jobs: Factory, tmp_path: Path
) -> None:
    f = write_cotahist(
        tmp_path / "COTAHIST_A2026.TXT",
        [
            cotahist_line(day="20261207", ticker="OLDT3", isin="BRRENAMEDOR0"),
            cotahist_line(day="20261208", ticker="OLDT3", isin="BRRENAMEDOR0"),
            cotahist_line(day="20261209", ticker="NEWT3", isin="BRRENAMEDOR0"),
            cotahist_line(day="20261210", ticker="NEWT3", isin="BRRENAMEDOR0"),
        ],
    )
    jobs, _ = make_jobs(lambda _r: httpx.Response(500))
    jobs.import_cotahist(f)
    instrument = session.scalars(select(Instrument)).one()
    assert instrument.ticker == "NEWT3"
    history = session.scalars(select(TickerHistory).order_by(TickerHistory.valid_from)).all()
    assert [(h.ticker, h.valid_from, h.valid_to) for h in history] == [
        ("NEWT3", date(2026, 12, 9), None),
        ("OLDT3", date(2026, 12, 7), date(2026, 12, 8)),
    ] or [(h.ticker, h.valid_from, h.valid_to) for h in history] == [
        ("OLDT3", date(2026, 12, 7), date(2026, 12, 8)),
        ("NEWT3", date(2026, 12, 9), None),
    ]
    assert session.scalar(select(func.count()).select_from(MarketBar)) == 4


def test_same_ticker_different_isin_is_a_different_instrument(
    session: Session, make_jobs: Factory, tmp_path: Path
) -> None:
    f = write_cotahist(
        tmp_path / "COTAHIST_A2026.TXT",
        [
            cotahist_line(day="20261207", ticker="REUS3", isin="BRPAPELAAAA0"),
            cotahist_line(day="20261208", ticker="REUS3", isin="BRPAPELBBBB0"),
        ],
    )
    jobs, _ = make_jobs(lambda _r: httpx.Response(500))
    jobs.import_cotahist(f)
    assert session.scalar(select(func.count()).select_from(Instrument)) == 2


def test_corrupted_file_fails_run_and_inserts_nothing(
    session: Session, make_jobs: Factory, tmp_path: Path
) -> None:
    bad = tmp_path / "COTAHIST_A2026.TXT"
    bad.write_bytes(
        ("\r\n".join([header(), cotahist_line(), trailer(99)]) + "\r\n").encode("latin-1")
    )
    jobs, _ = make_jobs(lambda _r: httpx.Response(500))
    with pytest.raises(ContractError, match="trailer"):
        jobs.import_cotahist(bad)
    assert session.scalar(select(func.count()).select_from(MarketBar)) == 0
    run = session.scalars(select(IngestionRun)).one()
    assert run.status == "FAILED" and "trailer" in (run.error or "")


def test_provider_divergence_is_reported_and_b3_has_priority(
    session: Session, make_jobs: Factory, tmp_path: Path
) -> None:
    f = write_cotahist(
        tmp_path / "COTAHIST_A2026.TXT",
        [cotahist_line(day="20261210", ticker="DEMO3", o=2500, h=2600, low=2450, c=2550)],
    )
    jobs, _ = make_jobs(
        lambda _r: json_response(
            historical_payload("DEMO3", [(date(2026, 12, 10), 25.0, 27.0, 24.5, 26.5, 1000)])
        ),
        include_raw=False,
    )
    jobs.import_cotahist(f)
    # BRAPI com includeRaw → base RAW comparável.
    jobs_raw, _ = make_jobs(
        lambda _r: json_response(
            _with_raw(
                historical_payload("DEMO3", [(date(2026, 12, 10), 25.0, 27.0, 24.5, 26.5, 1000)])
            )
        ),
        include_raw=True,
    )
    jobs_raw.ingest_brapi_bars(["DEMO3"], date(2026, 12, 10), date(2026, 12, 10))
    issue = session.scalars(
        select(DataQualityIssue).where(DataQualityIssue.rule_code == "PROVIDER_DIVERGENCE")
    ).one()
    assert issue.severity == "WARNING" and "B3_COTAHIST" in issue.message
    instrument = session.scalars(select(Instrument)).one()
    with TestClient(create_app()) as client:
        body = client.get(
            f"/api/v1/market/{instrument.id}/bars", params={"as_of": "2026-12-12T00:00:00Z"}
        ).json()
    assert [b["provider"] for b in body["bars"]] == ["B3_COTAHIST"]  # autoridade B3 > BRAPI
    assert body["bars"][0]["close"] == "25.50000000"
    only_brapi = client_get(instrument.id, provider="BRAPI")
    assert only_brapi["bars"][0]["close"] == "26.50000000"


def client_get(instrument_id: object, **params: str) -> dict[str, object]:
    with TestClient(create_app()) as client:
        return client.get(  # type: ignore[no-any-return]
            f"/api/v1/market/{instrument_id}/bars",
            params={"as_of": "2026-12-12T00:00:00Z", **params},
        ).json()


def _with_raw(payload: dict[str, object]) -> dict[str, object]:
    for result in payload["results"]:  # type: ignore[attr-defined]
        for p in result["data"]["historicalDataPrice"]:
            p.update(rawOpen=p["open"], rawHigh=p["high"], rawLow=p["low"], rawClose=p["close"])
    return payload
