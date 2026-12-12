"""Candidatos normalizados produzidos pelos adapters (ainda sem proveniência persistida)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

PRICE_BASIS_RAW = "RAW"
PRICE_BASIS_UNSPECIFIED = "PROVIDER_UNSPECIFIED"


@dataclass(frozen=True)
class InstrumentCandidate:
    ticker: str
    name: str
    asset_type: str  # STOCK | UNIT | ETF | BDR | INDEX | OTHER
    sector: str | None
    is_active: bool
    currency: str
    source: str
    isin: str | None = None
    cnpj: str | None = None
    valid_from: date | None = None
    valid_to: date | None = None


@dataclass(frozen=True)
class BarCandidate:
    ticker: str
    bar_date: date
    event_time: datetime
    open: Decimal | None
    high: Decimal | None
    low: Decimal | None
    close: Decimal | None
    adjusted_close: Decimal | None
    volume: Decimal | None
    price_basis: str
    provider: str
    isin: str | None = None
    name: str | None = None


@dataclass(frozen=True)
class QuoteCandidate:
    ticker: str
    provider: str
    price: Decimal | None
    day_open: Decimal | None
    day_high: Decimal | None
    day_low: Decimal | None
    previous_close: Decimal | None
    change_pct: Decimal | None
    volume: Decimal | None
    currency: str
    market_time: datetime


@dataclass(frozen=True)
class IssuerCandidate:
    cnpj: str
    cvm_code: str | None
    legal_name: str
    trade_name: str | None
    sector: str | None
    cvm_status: str | None


@dataclass(frozen=True)
class FilingCandidate:
    cnpj: str
    category: str  # DFP | ITR
    reference_date: date
    version: int
    protocol_id: str
    received_date: date
    document_url: str | None
