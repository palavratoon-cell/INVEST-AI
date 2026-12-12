"""Respostas da API de mercado; valores monetários serializados como string (spec 16)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, PlainSerializer

Money = Annotated[
    Decimal, PlainSerializer(lambda v: format(v, "f"), return_type=str, when_used="json")
]

QualityStatusLiteral = Literal["VALID", "SUSPECT", "INVALID"]
FreshnessLiteral = Literal["FRESH", "STALE", "EMPTY"]


class IssuerOut(BaseModel):
    cnpj: str | None
    cvm_code: str | None
    legal_name: str


class InstrumentOut(BaseModel):
    id: uuid.UUID
    ticker: str
    name: str
    asset_type: str
    sector: str | None
    isin: str | None
    currency: str
    is_active: bool
    is_tracked: bool
    is_demo: bool
    source: str
    issuer: IssuerOut | None
    last_bar_date: date | None


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class FreshnessOut(BaseModel):
    status: FreshnessLiteral
    age_days: int | None
    max_age_days: int


class BarOut(BaseModel):
    date: date
    open: Money | None
    high: Money | None
    low: Money | None
    close: Money | None
    adjusted_close: Money | None
    volume: Money | None
    price_basis: str
    provider: str
    revision: int
    quality_status: QualityStatusLiteral
    quality_flags: list[str]
    available_at: datetime
    availability_basis: str


class BarsResponse(BaseModel):
    instrument_id: uuid.UUID
    ticker: str
    interval: str
    as_of: datetime
    is_demo: bool
    data_source_mode: Literal["PROVIDER", "DEMO"]
    providers: list[str]
    last_bar_date: date | None
    last_available_at: datetime | None
    delay_seconds: int | None
    freshness: FreshnessOut
    excluded_invalid: int
    price_basis_note: str | None
    license_scope: str
    bars: list[BarOut]


class QuoteResponse(BaseModel):
    instrument_id: uuid.UUID
    ticker: str
    provider: str
    is_demo: bool
    data_source_mode: Literal["PROVIDER", "DEMO"]
    price: Money | None
    day_open: Money | None
    day_high: Money | None
    day_low: Money | None
    previous_close: Money | None
    change_pct: Money | None
    volume: Money | None
    currency: str
    market_time: datetime
    available_at: datetime
    ingestion_delay_seconds: int
    age_seconds: int
    freshness: FreshnessOut
    quality_status: QualityStatusLiteral
    quality_flags: list[str]
    as_of: datetime
    license_scope: str


class RunOut(BaseModel):
    job: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    records_seen: int
    records_inserted: int
    records_rejected: int
    error: str | None


class ProviderHealth(BaseModel):
    provider: str
    configured: bool
    last_run: RunOut | None
    last_success_at: datetime | None
    failed_runs_24h: int


class QualityIssueOut(BaseModel):
    provider: str
    rule_code: str
    severity: str
    ticker: str | None
    bar_date: date | None
    message: str
    detected_at: datetime


class Coverage(BaseModel):
    instruments_total: int
    instruments_tracked: int
    with_bars: int
    stale: int


class DataHealthResponse(BaseModel):
    as_of: datetime
    data_source_mode: Literal["PROVIDER", "DEMO"]
    providers: list[ProviderHealth]
    coverage: Coverage
    issues_last_7d: dict[str, int]
    recent_issues: list[QualityIssueOut]
    dead_letters: int
