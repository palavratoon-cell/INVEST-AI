from __future__ import annotations

import json
import random
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.db import get_engine, get_session_factory
from app.ingestion.jobs import IngestionJobs
from app.ingestion.raw_store import RawStore
from app.ingestion.service import IngestionService
from app.providers.base import HttpFetcher
from app.providers.brapi import BrapiProvider
from app.providers.cvm import CvmProvider

pytestmark = pytest.mark.integration

NOW = datetime(2026, 12, 11, 22, 0, tzinfo=UTC)  # 19:00 BRT: após o fechamento

TABLES = (
    "market.data_quality_issues",
    "market.ingestion_dead_letters",
    "research.filings",
    "market.quote_snapshots",
    "market.market_bars",
    "market.ticker_history",
    "market.instruments",
    "market.issuers",
    "market.ingestion_runs",
    "market.raw_objects",
)


@pytest.fixture(autouse=True)
def _clean_tables() -> Iterator[None]:
    with get_engine().begin() as conn:
        conn.execute(text("TRUNCATE " + ", ".join(TABLES) + " RESTART IDENTITY CASCADE"))
    yield


@pytest.fixture
def session() -> Iterator[Session]:
    with get_session_factory()() as s:
        yield s


Handler = Callable[[httpx.Request], httpx.Response]


def json_response(payload: object, status: int = 200) -> httpx.Response:
    return httpx.Response(status, content=json.dumps(payload).encode())


def sp_midnight_ts(d: date) -> int:
    from zoneinfo import ZoneInfo

    return int(datetime(d.year, d.month, d.day, tzinfo=ZoneInfo("America/Sao_Paulo")).timestamp())


def historical_payload(
    ticker: str, rows: list[tuple[date, float, float, float, float, int]]
) -> dict[str, object]:
    return {
        "results": [
            {
                "requestedSymbol": ticker,
                "symbol": ticker,
                "changed": False,
                "data": {
                    "usedInterval": "1d",
                    "usedRange": "custom",
                    "historicalDataPrice": [
                        {
                            "date": sp_midnight_ts(d),
                            "open": o,
                            "high": h,
                            "low": lo,
                            "close": c,
                            "volume": v,
                            "adjustedClose": c,
                        }
                        for d, o, h, lo, c, v in rows
                    ],
                },
            }
        ],
        "requestedAt": "2026-12-11T22:00:00.000Z",
        "took": 5,
    }


def quote_payload(ticker: str, price: float, market_time: str) -> dict[str, object]:
    return {
        "results": [
            {
                "requestedSymbol": ticker,
                "symbol": ticker,
                "changed": False,
                "data": {
                    "currency": "BRL",
                    "regularMarketPrice": price,
                    "regularMarketDayHigh": price + 0.5,
                    "regularMarketDayLow": price - 0.5,
                    "regularMarketChangePercent": 1.25,
                    "regularMarketTime": market_time,
                    "regularMarketVolume": 12345,
                    "regularMarketPreviousClose": price - 0.1,
                    "regularMarketOpen": price - 0.2,
                },
            }
        ],
        "requestedAt": market_time,
        "took": 1,
    }


@pytest.fixture
def make_jobs(
    session: Session, tmp_path: Path
) -> Callable[..., tuple[IngestionJobs, list[httpx.Request]]]:
    def factory(
        handler: Handler,
        *,
        token: str | None = "tok-test-not-real",
        clock: datetime = NOW,
        include_raw: bool = False,
    ) -> tuple[IngestionJobs, list[httpx.Request]]:
        calls: list[httpx.Request] = []

        def recording(request: httpx.Request) -> httpx.Response:
            calls.append(request)
            return handler(request)

        client = httpx.Client(transport=httpx.MockTransport(recording))
        sleeps = lambda _s: None  # noqa: E731
        service = IngestionService(session, RawStore(tmp_path / "raw"), clock=lambda: clock)
        brapi = BrapiProvider(
            HttpFetcher(client, "BRAPI", sleep=sleeps, rng=random.Random(1)),  # noqa: S311
            "https://brapi.dev",
            token,
            include_raw=include_raw,
        )
        cvm = CvmProvider(
            HttpFetcher(client, "CVM", sleep=sleeps, rng=random.Random(2)),  # noqa: S311
            "https://dados.cvm.gov.br",
        )
        return IngestionJobs(service, brapi=brapi, cvm=cvm, brapi_enabled=token is not None), calls

    return factory
