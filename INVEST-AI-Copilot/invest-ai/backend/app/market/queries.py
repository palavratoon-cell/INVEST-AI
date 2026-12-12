"""Consultas point-in-time sobre dados canônicos (spec 3.2: `available_at <= as_of`)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.orm import Session

from app.db.models.market import Instrument, Issuer, MarketBar, QuoteSnapshot

# Autoridade de mercado (spec 3): B3 acima da BRAPI; DEMO isolado.
PROVIDER_PRIORITY = {"B3_COTAHIST": 0, "BRAPI": 1, "DEMO": 2}


@dataclass(frozen=True)
class InstrumentRow:
    instrument: Instrument
    issuer: Issuer | None
    last_bar_date: date | None


def list_instruments(
    session: Session,
    *,
    search: str | None,
    asset_type: str | None,
    active: bool | None,
    tracked: bool | None,
    limit: int,
    offset: int,
) -> tuple[list[InstrumentRow], int]:
    base = select(Instrument)
    if search:
        like = f"%{search.strip()}%"
        base = base.where(Instrument.ticker.ilike(like) | Instrument.name.ilike(like))
    if asset_type:
        base = base.where(Instrument.asset_type == asset_type)
    if active is not None:
        base = base.where(Instrument.is_active == active)
    if tracked is not None:
        base = base.where(Instrument.is_tracked == tracked)

    total = session.scalar(select(func.count()).select_from(base.subquery())) or 0
    instruments = list(
        session.scalars(
            base.order_by(Instrument.ticker, Instrument.created_at).limit(limit).offset(offset)
        )
    )
    ids = [i.id for i in instruments]
    last_dates: dict[uuid.UUID, date] = {}
    if ids:
        last_dates = {
            row[0]: row[1]
            for row in session.execute(
                select(MarketBar.instrument_id, func.max(MarketBar.bar_date))
                .where(MarketBar.instrument_id.in_(ids), MarketBar.quality_status != "INVALID")
                .group_by(MarketBar.instrument_id)
            )
        }
    issuer_ids = {i.issuer_id for i in instruments if i.issuer_id}
    issuers = (
        {i.id: i for i in session.scalars(select(Issuer).where(Issuer.id.in_(issuer_ids)))}
        if issuer_ids
        else {}
    )
    rows = [
        InstrumentRow(i, issuers.get(i.issuer_id) if i.issuer_id else None, last_dates.get(i.id))
        for i in instruments
    ]
    return rows, int(total)


def get_instrument(session: Session, instrument_id: uuid.UUID) -> InstrumentRow | None:
    instrument = session.get(Instrument, instrument_id)
    if instrument is None:
        return None
    issuer = session.get(Issuer, instrument.issuer_id) if instrument.issuer_id else None
    last = session.scalar(
        select(func.max(MarketBar.bar_date)).where(
            MarketBar.instrument_id == instrument.id, MarketBar.quality_status != "INVALID"
        )
    )
    return InstrumentRow(instrument, issuer, last)


def select_bars_as_of(
    session: Session,
    instrument_id: uuid.UUID,
    *,
    interval: str,
    as_of: datetime,
    start: date | None,
    end: date | None,
    provider: str | None,
    limit: int,
) -> tuple[list[MarketBar], int]:
    """Barras conhecidas em `as_of`: última revisão disponível por (data, provedor) e, entre
    provedores, o de maior autoridade. Retorna (barras ordenadas asc, nº de INVALID excluídas)."""
    stmt = (
        select(MarketBar)
        .where(
            MarketBar.instrument_id == instrument_id,
            MarketBar.interval == interval,
            MarketBar.available_at <= as_of,
        )
        .ext(distinct_on(MarketBar.bar_date, MarketBar.provider))
        .order_by(MarketBar.bar_date.desc(), MarketBar.provider, MarketBar.revision.desc())
    )
    if start:
        stmt = stmt.where(MarketBar.bar_date >= start)
    if end:
        stmt = stmt.where(MarketBar.bar_date <= end)
    if provider:
        stmt = stmt.where(MarketBar.provider == provider)
    candidates = list(session.scalars(stmt.limit(limit * 4)))
    excluded = sum(1 for b in candidates if b.quality_status == "INVALID")

    chosen: dict[date, MarketBar] = {}
    for bar in candidates:
        if bar.quality_status == "INVALID":
            continue  # dado inválido nunca é servido nem substitui outro provedor
        current = chosen.get(bar.bar_date)
        if current is None or PROVIDER_PRIORITY.get(bar.provider, 99) < PROVIDER_PRIORITY.get(
            current.provider, 99
        ):
            chosen[bar.bar_date] = bar
    visible = [chosen[d] for d in sorted(chosen, reverse=True)][:limit]
    visible.sort(key=lambda b: b.bar_date)
    return visible, excluded


def latest_quote_as_of(
    session: Session, instrument_id: uuid.UUID, as_of: datetime
) -> QuoteSnapshot | None:
    return session.scalar(
        select(QuoteSnapshot)
        .where(
            QuoteSnapshot.instrument_id == instrument_id,
            QuoteSnapshot.available_at <= as_of,
            QuoteSnapshot.quality_status != "INVALID",
        )
        .order_by(QuoteSnapshot.market_time.desc())
        .limit(1)
    )
