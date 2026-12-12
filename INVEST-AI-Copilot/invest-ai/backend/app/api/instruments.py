"""GET /instruments e /instruments/{id} (spec 16)."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.errors import ApiError
from app.market import queries
from app.market.schemas import InstrumentOut, IssuerOut, Page

router = APIRouter(prefix="/instruments", tags=["instruments"])


def _to_out(row: queries.InstrumentRow) -> InstrumentOut:
    i = row.instrument
    issuer = (
        IssuerOut(
            cnpj=row.issuer.cnpj, cvm_code=row.issuer.cvm_code, legal_name=row.issuer.legal_name
        )
        if row.issuer
        else None
    )
    return InstrumentOut(
        id=i.id,
        ticker=i.ticker,
        name=i.name,
        asset_type=i.asset_type,
        sector=i.sector,
        isin=i.isin,
        currency=i.currency,
        is_active=i.is_active,
        is_tracked=i.is_tracked,
        is_demo=i.is_demo,
        source=i.source,
        issuer=issuer,
        last_bar_date=row.last_bar_date,
    )


@router.get("", response_model=Page[InstrumentOut])
def list_instruments(
    session: Annotated[Session, Depends(get_session)],
    search: Annotated[str | None, Query(max_length=64)] = None,
    asset_type: Annotated[str | None, Query(pattern="^(STOCK|UNIT|ETF|BDR|INDEX|OTHER)$")] = None,
    active: bool | None = None,
    tracked: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page[InstrumentOut]:
    rows, total = queries.list_instruments(
        session,
        search=search,
        asset_type=asset_type,
        active=active,
        tracked=tracked,
        limit=limit,
        offset=offset,
    )
    return Page[InstrumentOut](
        items=[_to_out(r) for r in rows], total=total, limit=limit, offset=offset
    )


@router.get("/{instrument_id}", response_model=InstrumentOut)
def get_instrument(
    instrument_id: uuid.UUID, session: Annotated[Session, Depends(get_session)]
) -> InstrumentOut:
    row = queries.get_instrument(session, instrument_id)
    if row is None:
        raise ApiError(404, "INSTRUMENT_NOT_FOUND", "Instrumento não encontrado.")
    return _to_out(row)
