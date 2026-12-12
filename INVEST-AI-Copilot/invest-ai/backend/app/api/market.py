"""Candles e cotação (/market/{id}/bars e /quote) com origem, atraso e frescor (spec 16)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.errors import ApiError
from app.core.time import SAO_PAULO
from app.data_quality.rules import freshness_of
from app.market import queries
from app.market.params import resolve_as_of
from app.market.schemas import BarOut, BarsResponse, FreshnessOut, QuoteResponse
from app.providers import brapi

router = APIRouter(prefix="/market", tags=["market"])

LICENSE_BY_PROVIDER = {
    "BRAPI": brapi.LICENSE_SCOPE,
    "B3_COTAHIST": "Arquivo COTAHIST fornecido pelo usuário; uso pessoal, sem redistribuição",
    "DEMO": "Dados sintéticos DEMO: não representam o mercado; não usar em decisões",
}
UNSPECIFIED_NOTE = (
    "Provedor não informa se OHLC é bruto ou ajustado: não usar como preço de ordem/caixa."
)


def _data_source(settings: Settings) -> Literal["PROVIDER", "DEMO"]:
    return "PROVIDER" if settings.data_source_mode.value == "PROVIDER" else "DEMO"


@router.get("/{instrument_id}/bars", response_model=BarsResponse)
def get_bars(
    instrument_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    interval: Literal["1d"] = "1d",
    start: date | None = None,
    end: date | None = None,
    as_of: datetime | None = None,
    provider: Annotated[str | None, Query(pattern="^[A-Z0-9_]{2,32}$")] = None,
    limit: Annotated[int, Query(ge=1, le=5000)] = 500,
) -> BarsResponse:
    row = queries.get_instrument(session, instrument_id)
    if row is None:
        raise ApiError(404, "INSTRUMENT_NOT_FOUND", "Instrumento não encontrado.")
    if start and end and start > end:
        raise ApiError(422, "INVALID_RANGE", "start deve ser anterior ou igual a end.")
    moment = resolve_as_of(as_of)
    bars, excluded = queries.select_bars_as_of(
        session,
        instrument_id,
        interval=interval,
        as_of=moment,
        start=start,
        end=end,
        provider=provider,
        limit=limit,
    )
    today = moment.astimezone(SAO_PAULO).date()
    last = bars[-1] if bars else None
    status, age = freshness_of(
        last.bar_date if last else None, today, settings.eod_max_staleness_days
    )
    providers = sorted({b.provider for b in bars})
    unspecified = any(b.price_basis == "PROVIDER_UNSPECIFIED" for b in bars)
    licenses = "; ".join(LICENSE_BY_PROVIDER.get(p, p) for p in providers) or "—"
    return BarsResponse(
        instrument_id=row.instrument.id,
        ticker=row.instrument.ticker,
        interval=interval,
        as_of=moment,
        is_demo=row.instrument.is_demo,
        data_source_mode=_data_source(settings),
        providers=providers,
        last_bar_date=last.bar_date if last else None,
        last_available_at=last.available_at if last else None,
        delay_seconds=max(0, int((moment - last.event_time).total_seconds())) if last else None,
        freshness=FreshnessOut(
            status=status.value, age_days=age, max_age_days=settings.eod_max_staleness_days
        ),
        excluded_invalid=excluded,
        price_basis_note=UNSPECIFIED_NOTE if unspecified else None,
        license_scope=licenses,
        bars=[
            BarOut(
                date=b.bar_date,
                open=b.open,
                high=b.high,
                low=b.low,
                close=b.close,
                adjusted_close=b.adjusted_close,
                volume=b.volume,
                price_basis=b.price_basis,
                provider=b.provider,
                revision=b.revision,
                quality_status=b.quality_status,
                quality_flags=list(b.quality_flags),
                available_at=b.available_at,
                availability_basis=b.availability_basis,
            )
            for b in bars
        ],
    )


@router.get("/{instrument_id}/quote", response_model=QuoteResponse)
def get_quote(
    instrument_id: uuid.UUID,
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
    as_of: datetime | None = None,
) -> QuoteResponse:
    row = queries.get_instrument(session, instrument_id)
    if row is None:
        raise ApiError(404, "INSTRUMENT_NOT_FOUND", "Instrumento não encontrado.")
    moment = resolve_as_of(as_of)
    quote = queries.latest_quote_as_of(session, instrument_id, moment)
    if quote is None:
        raise ApiError(404, "NO_DATA", "Sem cotação disponível para este instrumento.")
    today = moment.astimezone(SAO_PAULO).date()
    status, age = freshness_of(
        quote.market_time.astimezone(SAO_PAULO).date(), today, settings.eod_max_staleness_days
    )
    return QuoteResponse(
        instrument_id=row.instrument.id,
        ticker=row.instrument.ticker,
        provider=quote.provider,
        is_demo=quote.is_demo,
        data_source_mode=_data_source(settings),
        price=quote.price,
        day_open=quote.day_open,
        day_high=quote.day_high,
        day_low=quote.day_low,
        previous_close=quote.previous_close,
        change_pct=quote.change_pct,
        volume=quote.volume,
        currency=quote.currency,
        market_time=quote.market_time,
        available_at=quote.available_at,
        ingestion_delay_seconds=quote.delay_seconds,
        age_seconds=max(0, int((moment - quote.market_time).total_seconds())),
        freshness=FreshnessOut(
            status=status.value, age_days=age, max_age_days=settings.eod_max_staleness_days
        ),
        quality_status=quote.quality_status,
        quality_flags=list(quote.quality_flags),
        as_of=moment,
        license_scope=LICENSE_BY_PROVIDER.get(quote.provider, quote.provider),
    )
