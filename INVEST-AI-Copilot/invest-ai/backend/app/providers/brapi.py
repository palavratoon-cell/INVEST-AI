"""Adapter BRAPI (EOD). Contrato verificado no OpenAPI oficial https://brapi.dev/swagger/latest.json
em 11/12/2026: GET /api/v2/stocks/quote, /api/v2/stocks/historical, /api/v2/tickers.

BRAPI é fornecedor de dados, não corretora. Auth: `Authorization: Bearer <token>` (nunca na URL).
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.core.time import SAO_PAULO
from app.providers.base import ContractError, HttpFetcher, ProviderAuthError, RawResponse
from app.providers.candidates import (
    PRICE_BASIS_RAW,
    PRICE_BASIS_UNSPECIFIED,
    BarCandidate,
    InstrumentCandidate,
    QuoteCandidate,
)

PROVIDER = "BRAPI"
LICENSE_SCOPE = "BRAPI-plano-do-usuario: uso pessoal; redistribuição sujeita ao contrato do plano"
# Fechamento regular aproximado (18:00 America/Sao_Paulo) — mesmo valor usado pela BRAPI em
# `regularMarketTime` (21:00Z) observado em 11/12/2026.
BAR_CLOSE_LOCAL = time(18, 0)

_ASSET_TYPE_BY_SUBTYPE = {"stock": "STOCK", "unit": "UNIT", "etf": "ETF", "bdr": "BDR"}


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class _HistoricalPrice(_Model):
    date: int
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    close: Decimal | None = None
    volume: Decimal | None = None
    adjusted_close: Decimal | None = Field(default=None, alias="adjustedClose")
    raw_open: Decimal | None = Field(default=None, alias="rawOpen")
    raw_high: Decimal | None = Field(default=None, alias="rawHigh")
    raw_low: Decimal | None = Field(default=None, alias="rawLow")
    raw_close: Decimal | None = Field(default=None, alias="rawClose")


class _HistoricalSeries(_Model):
    used_interval: str = Field(alias="usedInterval")
    used_range: str = Field(alias="usedRange")
    prices: list[_HistoricalPrice] = Field(alias="historicalDataPrice")


class _HistoricalResult(_Model):
    requested_symbol: str = Field(alias="requestedSymbol")
    symbol: str
    changed: bool
    data: _HistoricalSeries


class _HistoricalResponse(_Model):
    results: list[_HistoricalResult]


class _QuoteSnapshot(_Model):
    currency: str
    price: Decimal | None = Field(default=None, alias="regularMarketPrice")
    high: Decimal | None = Field(default=None, alias="regularMarketDayHigh")
    low: Decimal | None = Field(default=None, alias="regularMarketDayLow")
    change_pct: Decimal | None = Field(default=None, alias="regularMarketChangePercent")
    market_time: datetime = Field(alias="regularMarketTime")
    volume: Decimal | None = Field(default=None, alias="regularMarketVolume")
    previous_close: Decimal | None = Field(default=None, alias="regularMarketPreviousClose")
    open: Decimal | None = Field(default=None, alias="regularMarketOpen")


class _QuoteResult(_Model):
    requested_symbol: str = Field(alias="requestedSymbol")
    symbol: str
    changed: bool
    data: _QuoteSnapshot


class _QuoteResponse(_Model):
    results: list[_QuoteResult]


class _TickerItem(_Model):
    symbol: str
    name: str
    # O OpenAPI declara string obrigatória, mas a API real devolve null para alguns ativos.
    sub_type: str | None = Field(default=None, alias="subType")
    currency: str
    sector: str | None = None
    is_active: bool = Field(alias="isActive")


class _Pagination(_Model):
    has_next_page: bool = Field(alias="hasNextPage")


class _TickerResponse(_Model):
    results: list[_TickerItem]
    pagination: _Pagination


@dataclass(frozen=True)
class FetchResult[T]:
    raw: RawResponse
    items: list[T]
    skipped: int = 0


def _loads(raw: RawResponse) -> Any:
    # parse_float=Decimal preserva o texto numérico exato (sem erro de binário flutuante).
    try:
        return json.loads(raw.body, parse_float=Decimal)
    except json.JSONDecodeError as exc:
        raise ContractError("BRAPI: resposta não é JSON válido") from exc


def _validate[M: BaseModel](model: type[M], payload: Any, what: str) -> M:
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        fields = ", ".join(".".join(str(p) for p in e["loc"]) for e in exc.errors()[:5])
        raise ContractError(f"BRAPI: contrato de {what} violado (campos: {fields})") from exc


def bar_event_time(bar_date: date) -> datetime:
    return datetime.combine(bar_date, BAR_CLOSE_LOCAL, tzinfo=SAO_PAULO).astimezone(UTC)


class BrapiProvider:
    name = PROVIDER

    def __init__(
        self,
        fetcher: HttpFetcher,
        base_url: str,
        token: str | None,
        *,
        include_raw: bool = False,
        max_symbols_per_call: int = 1,
        max_ticker_pages: int = 50,
    ) -> None:
        self._fetcher = fetcher
        self._base = base_url.rstrip("/")
        self._token = token
        self._include_raw = include_raw
        self._max_symbols = max(1, max_symbols_per_call)
        self._max_pages = max_ticker_pages

    @property
    def max_symbols(self) -> int:
        return self._max_symbols

    def _headers(self, *, required: bool) -> dict[str, str]:
        if not self._token:
            if required:
                raise ProviderAuthError("BRAPI: BRAPI_TOKEN não configurado")
            return {"Accept": "application/json"}
        return {"Accept": "application/json", "Authorization": f"Bearer {self._token}"}

    def fetch_instruments(self) -> list[FetchResult[InstrumentCandidate]]:
        """Lista paginada de tickers (rota pública, não exige token)."""
        results: list[FetchResult[InstrumentCandidate]] = []
        for page in range(1, self._max_pages + 1):
            raw = self._fetcher.get(
                f"{self._base}/api/v2/tickers",
                kind="tickers",
                params={"page": str(page), "limit": "100", "sortBy": "symbol", "sortOrder": "asc"},
                headers=self._headers(required=False),
                cache_ttl=3600,
            )
            parsed = _validate(_TickerResponse, _loads(raw), "tickers")
            items: list[InstrumentCandidate] = []
            skipped = 0
            for t in parsed.results:
                asset_type = _ASSET_TYPE_BY_SUBTYPE.get(t.sub_type or "")
                if asset_type is None:  # fundos (FII/FIDC...) estão fora do escopo inicial
                    skipped += 1
                    continue
                items.append(
                    InstrumentCandidate(
                        ticker=t.symbol.upper(),
                        name=t.name,
                        asset_type=asset_type,
                        sector=t.sector,
                        is_active=t.is_active,
                        currency=t.currency,
                        source=PROVIDER,
                    )
                )
            results.append(FetchResult(raw=raw, items=items, skipped=skipped))
            if not parsed.pagination.has_next_page:
                break
        return results

    def fetch_bars(self, ticker: str, start: date, end: date) -> FetchResult[BarCandidate]:
        params = {
            "symbols": ticker,
            "interval": "1d",
            "startDate": start.isoformat(),
            "endDate": end.isoformat(),
            "sortOrder": "asc",
        }
        if self._include_raw:
            params["includeRaw"] = "true"
        raw = self._fetcher.get(
            f"{self._base}/api/v2/stocks/historical",
            kind="historical",
            params=params,
            headers=self._headers(required=True),
            cache_ttl=900,
        )
        parsed = _validate(_HistoricalResponse, _loads(raw), "histórico")
        bars: list[BarCandidate] = []
        for result in parsed.results:
            if result.symbol.upper() != ticker.upper():
                # Ticker antigo resolvido para outro: não misturar séries (spec 3.2).
                raise ContractError(
                    f"BRAPI: ticker retornado ({result.symbol}) difere do solicitado ({ticker})"
                )
            for p in result.data.prices:
                bar_date = datetime.fromtimestamp(p.date, tz=UTC).astimezone(SAO_PAULO).date()
                has_raw = p.raw_close is not None
                bars.append(
                    BarCandidate(
                        ticker=ticker.upper(),
                        bar_date=bar_date,
                        event_time=bar_event_time(bar_date),
                        open=p.raw_open if has_raw else p.open,
                        high=p.raw_high if has_raw else p.high,
                        low=p.raw_low if has_raw else p.low,
                        close=p.raw_close if has_raw else p.close,
                        adjusted_close=p.adjusted_close,
                        volume=p.volume,
                        # Sem raw*, OHLC pode estar ajustado (doc BRAPI): base não especificada.
                        price_basis=PRICE_BASIS_RAW if has_raw else PRICE_BASIS_UNSPECIFIED,
                        provider=PROVIDER,
                    )
                )
        return FetchResult(raw=raw, items=bars)

    def fetch_quote(self, tickers: list[str]) -> list[FetchResult[QuoteCandidate]]:
        out: list[FetchResult[QuoteCandidate]] = []
        for i in range(0, len(tickers), self._max_symbols):
            chunk = tickers[i : i + self._max_symbols]
            raw = self._fetcher.get(
                f"{self._base}/api/v2/stocks/quote",
                kind="quote",
                params={"symbols": ",".join(chunk)},
                headers=self._headers(required=True),
                cache_ttl=60,
            )
            parsed = _validate(_QuoteResponse, _loads(raw), "cotação")
            if any(r.data.market_time.tzinfo is None for r in parsed.results):
                raise ContractError("BRAPI: regularMarketTime sem fuso horário")
            items = [
                QuoteCandidate(
                    ticker=r.symbol.upper(),
                    provider=PROVIDER,
                    price=r.data.price,
                    day_open=r.data.open,
                    day_high=r.data.high,
                    day_low=r.data.low,
                    previous_close=r.data.previous_close,
                    change_pct=r.data.change_pct,
                    volume=r.data.volume,
                    currency=r.data.currency,
                    market_time=r.data.market_time.astimezone(UTC),
                )
                for r in parsed.results
            ]
            out.append(FetchResult(raw=raw, items=items))
        return out
