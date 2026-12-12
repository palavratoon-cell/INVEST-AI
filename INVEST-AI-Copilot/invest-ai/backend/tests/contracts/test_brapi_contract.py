"""Contratos do adapter BRAPI. Os payloads abaixo são SINTÉTICOS (ticker DEMO3) e seguem o schema
do OpenAPI oficial (https://brapi.dev/swagger/latest.json, verificado em 11/12/2026)."""

from __future__ import annotations

import json
import random
from datetime import UTC, date, datetime
from decimal import Decimal

import httpx
import pytest

from app.providers.base import ContractError, HttpFetcher, ProviderAuthError
from app.providers.brapi import BrapiProvider

# 1796958000 = 2026-12-11T03:00:00Z = 00:00 America/Sao_Paulo (padrão observado no provedor)
HISTORICAL = {
    "results": [
        {
            "requestedSymbol": "DEMO3",
            "symbol": "DEMO3",
            "changed": False,
            "data": {
                "usedInterval": "1d",
                "usedRange": "custom",
                "historicalDataPrice": [
                    {
                        "date": 1796871600,
                        "open": 10.10,
                        "high": 10.9,
                        "low": 10.0,
                        "close": 10.5,
                        "volume": 1000,
                        "adjustedClose": 10.25,
                    },
                    {
                        "date": 1796958000,
                        "open": 10.5,
                        "high": 11.0,
                        "low": 10.4,
                        "close": 10.8,
                        "volume": 2000,
                        "adjustedClose": 10.8,
                    },
                ],
            },
        }
    ],
    "requestedAt": "2026-12-12T03:34:25.124Z",
    "took": 10,
}
QUOTE = {
    "results": [
        {
            "requestedSymbol": "DEMO3",
            "symbol": "DEMO3",
            "changed": False,
            "data": {
                "shortName": "DEMO3",
                "longName": "Demo SA",
                "currency": "BRL",
                "regularMarketPrice": 10.8,
                "regularMarketDayHigh": 11.0,
                "regularMarketDayLow": 10.4,
                "regularMarketDayRange": "10.4 - 11.0",
                "regularMarketChange": 0.3,
                "regularMarketChangePercent": 2.8571,
                "regularMarketTime": "2026-12-11T21:00:00.000Z",
                "marketCap": None,
                "regularMarketVolume": 2000,
                "regularMarketPreviousClose": 10.5,
                "regularMarketOpen": 10.5,
                "fiftyTwoWeekRange": "8 - 12",
                "fiftyTwoWeekLow": 8,
                "fiftyTwoWeekHigh": 12,
                "logourl": "https://example.invalid/x.svg",
            },
        }
    ],
    "requestedAt": "2026-12-12T03:34:40.529Z",
    "took": 0,
}


def provider(
    payloads: list[object | httpx.Response],
    token: str | None = "tok-secret-123",
    **kw: object,
) -> tuple[BrapiProvider, list[httpx.Request]]:
    calls: list[httpx.Request] = []
    queue = list(payloads)

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        item = queue.pop(0)
        if isinstance(item, httpx.Response):
            return item
        return httpx.Response(200, content=json.dumps(item).encode())

    fetcher = HttpFetcher(
        httpx.Client(transport=httpx.MockTransport(respond)),
        "BRAPI",
        sleep=lambda _s: None,
        rng=random.Random(1),  # noqa: S311
    )
    return BrapiProvider(fetcher, "https://brapi.dev", token, **kw), calls  # type: ignore[arg-type]


def test_historical_contract_parses_exact_decimals_and_sao_paulo_dates() -> None:
    p, calls = provider([HISTORICAL])
    result = p.fetch_bars("DEMO3", date(2026, 12, 10), date(2026, 12, 11))
    first, second = result.items
    assert (first.bar_date, second.bar_date) == (date(2026, 12, 10), date(2026, 12, 11))
    assert first.open == Decimal("10.10")  # texto numérico exato, sem ruído de float
    assert first.adjusted_close == Decimal("10.25")
    assert first.volume == Decimal(1000)
    assert first.price_basis == "PROVIDER_UNSPECIFIED"
    assert first.event_time == datetime(2026, 12, 10, 21, 0, tzinfo=UTC)
    assert result.raw.sha256 and result.raw.provider == "BRAPI"
    req = calls[0]
    assert req.url.path == "/api/v2/stocks/historical"
    assert req.url.params["symbols"] == "DEMO3"
    assert req.url.params["interval"] == "1d"
    assert req.url.params["startDate"] == "2026-12-10"
    assert req.headers["Authorization"] == "Bearer tok-secret-123"
    assert "tok-secret-123" not in str(req.url)
    assert "tok-secret-123" not in result.raw.url


def test_include_raw_uses_raw_prices_and_marks_basis_raw() -> None:
    payload = json.loads(json.dumps(HISTORICAL))
    price = payload["results"][0]["data"]["historicalDataPrice"][0]
    price.update({"rawOpen": 10.3, "rawHigh": 11.1, "rawLow": 10.1, "rawClose": 10.6})
    p, calls = provider([payload], include_raw=True)
    bar = p.fetch_bars("DEMO3", date(2026, 12, 10), date(2026, 12, 11)).items[0]
    assert bar.close == Decimal("10.6") and bar.price_basis == "RAW"
    assert bar.adjusted_close == Decimal("10.25")
    assert calls[0].url.params["includeRaw"] == "true"


def test_null_ohlc_for_index_like_series_is_preserved_as_none() -> None:
    payload = json.loads(json.dumps(HISTORICAL))
    price = payload["results"][0]["data"]["historicalDataPrice"][0]
    price.update({"open": None, "high": None, "low": None, "volume": None})
    p, _ = provider([payload])
    bar = p.fetch_bars("DEMO3", date(2026, 12, 10), date(2026, 12, 11)).items[0]
    assert bar.open is None and bar.volume is None and bar.close == Decimal("10.5")


def test_ticker_substitution_is_rejected() -> None:
    payload = json.loads(json.dumps(HISTORICAL))
    payload["results"][0]["symbol"] = "OTHR3"
    p, _ = provider([payload])
    with pytest.raises(ContractError, match="difere"):
        p.fetch_bars("DEMO3", date(2026, 12, 10), date(2026, 12, 11))


def test_schema_violation_raises_contract_error() -> None:
    payload = json.loads(json.dumps(HISTORICAL))
    del payload["results"][0]["data"]["historicalDataPrice"][0]["date"]
    p, _ = provider([payload])
    with pytest.raises(ContractError, match="contrato de histórico"):
        p.fetch_bars("DEMO3", date(2026, 12, 10), date(2026, 12, 11))
    p2, _ = provider([httpx.Response(200, content=b"<html>not json</html>")])
    with pytest.raises(ContractError, match="JSON"):
        p2.fetch_bars("DEMO3", date(2026, 12, 10), date(2026, 12, 11))


def test_quote_contract() -> None:
    p, calls = provider([QUOTE])
    (page,) = p.fetch_quote(["DEMO3"])
    quote = page.items[0]
    assert quote.price == Decimal("10.8") and quote.change_pct == Decimal("2.8571")
    assert quote.market_time == datetime(2026, 12, 11, 21, 0, tzinfo=UTC)
    assert calls[0].url.params["symbols"] == "DEMO3"


def test_quote_batches_by_plan_limit() -> None:
    p, calls = provider([QUOTE, QUOTE, QUOTE], max_symbols_per_call=2)
    pages = p.fetch_quote(["A3", "B3", "C3", "D3", "E3"])
    assert len(pages) == 3
    assert calls[0].url.params["symbols"] == "A3,B3"


def test_quote_without_timezone_is_contract_error() -> None:
    payload = json.loads(json.dumps(QUOTE))
    payload["results"][0]["data"]["regularMarketTime"] = "2026-12-11T21:00:00"
    p, _ = provider([payload])
    with pytest.raises(ContractError, match="fuso"):
        p.fetch_quote(["DEMO3"])


def test_authenticated_endpoints_require_token_but_tickers_do_not() -> None:
    p, calls = provider([], token=None)
    with pytest.raises(ProviderAuthError):
        p.fetch_bars("DEMO3", date(2026, 12, 10), date(2026, 12, 11))
    with pytest.raises(ProviderAuthError):
        p.fetch_quote(["DEMO3"])
    assert calls == []  # nenhuma chamada sem credencial


def test_tickers_pagination_and_scope_filter() -> None:
    def page(n: int, has_next: bool, items: list[dict[str, object]]) -> dict[str, object]:
        return {
            "results": items,
            "indexes": [],
            "facets": {},
            "pagination": {
                "page": n,
                "limit": 100,
                "totalItems": 3,
                "totalPages": 2,
                "hasNextPage": has_next,
            },
        }

    def item(sym: str, sub: str, active: bool = True) -> dict[str, object]:
        return {
            "symbol": sym,
            "name": f"{sym} SA",
            "longName": None,
            "assetType": "stock",
            "subType": sub,
            "exchange": "B3",
            "currency": "BRL",
            "sector": "Finance",
            "subsector": None,
            "isActive": active,
        }

    p, calls = provider(
        [
            page(
                1,
                True,
                [
                    item("DEMO3", "stock"),
                    item("DEMO11", "unit"),
                    item("FUND11", "fii"),
                    {**item("NULL3", "stock"), "subType": None},
                ],
            ),
            page(2, False, [item("DEMO4", "stock", active=False)]),
        ],
        token=None,
    )
    pages = p.fetch_instruments()
    assert len(pages) == 2 and calls[0].url.params["page"] == "1"
    first = pages[0]
    assert [(i.ticker, i.asset_type) for i in first.items] == [
        ("DEMO3", "STOCK"),
        ("DEMO11", "UNIT"),
    ]
    assert first.skipped == 2  # FII (fora do escopo inicial) e subType nulo (visto na API real)
    assert pages[1].items[0].is_active is False
    assert "Authorization" not in calls[0].headers  # rota pública
