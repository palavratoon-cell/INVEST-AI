"""Modelos do schema `market` e `research.filings` (Fase 1; spec 15).

Convenções: UUID, timestamps UTC (timestamptz), NUMERIC para valores financeiros (nunca float).
Todo dado observado carrega `provider`, `ingested_at`, `available_at` e `raw_object_id`.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

PRICE = Numeric(24, 8)
QTY = Numeric(28, 4)


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(PG_UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)


def _now() -> Mapped[datetime]:
    return mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())


class Issuer(Base):
    __tablename__ = "issuers"
    __table_args__ = {"schema": "market"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = _uuid_pk()
    cnpj: Mapped[str | None] = mapped_column(String(18), unique=True)
    cvm_code: Mapped[str | None] = mapped_column(String(10), unique=True)
    legal_name: Mapped[str] = mapped_column(String(256), nullable=False)
    trade_name: Mapped[str | None] = mapped_column(String(256))
    sector: Mapped[str | None] = mapped_column(String(128))
    cvm_status: Mapped[str | None] = mapped_column(String(64))
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = _now()
    updated_at: Mapped[datetime] = _now()


class Instrument(Base):
    __tablename__ = "instruments"
    __table_args__ = (
        CheckConstraint(
            "asset_type IN ('STOCK','UNIT','ETF','BDR','INDEX','OTHER')", name="asset_type"
        ),
        Index("ix_instruments_ticker", "ticker"),
        {"schema": "market"},
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    # `ticker` denormaliza a vigência atual de ticker_history para consulta rápida.
    ticker: Mapped[str] = mapped_column(String(12), nullable=False)
    isin: Mapped[str | None] = mapped_column(String(12), unique=True)
    issuer_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.issuers.id")
    )
    asset_type: Mapped[str] = mapped_column(String(8), nullable=False)
    name: Mapped[str] = mapped_column(String(256), nullable=False)
    sector: Mapped[str | None] = mapped_column(String(128))
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="BRL")
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    is_tracked: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    source: Mapped[str] = mapped_column(String(32), nullable=False)
    created_at: Mapped[datetime] = _now()

    issuer: Mapped[Issuer | None] = relationship()
    ticker_history: Mapped[list[TickerHistory]] = relationship(back_populates="instrument")


class TickerHistory(Base):
    __tablename__ = "ticker_history"
    __table_args__ = (
        UniqueConstraint("ticker", "valid_from", name="uq_ticker_history_ticker_valid_from"),
        {"schema": "market"},
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    instrument_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.instruments.id"), nullable=False, index=True
    )
    ticker: Mapped[str] = mapped_column(String(12), nullable=False)
    valid_from: Mapped[date] = mapped_column(Date, nullable=False)
    valid_to: Mapped[date | None] = mapped_column(Date)
    source: Mapped[str] = mapped_column(String(32), nullable=False)

    instrument: Mapped[Instrument] = relationship(back_populates="ticker_history")


class RawObject(Base):
    """Metadados do corpo bruto imutável (conteúdo em disco, endereçado pelo SHA-256)."""

    __tablename__ = "raw_objects"
    __table_args__ = (
        UniqueConstraint("provider", "kind", "sha256", name="uq_raw_objects_provider_kind_sha256"),
        {"schema": "market"},
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    kind: Mapped[str] = mapped_column(String(64), nullable=False)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str | None] = mapped_column(String(128))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    request_meta: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)


class IngestionRun(Base):
    __tablename__ = "ingestion_runs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('RUNNING','SUCCEEDED','PARTIAL','FAILED','SKIPPED')", name="status"
        ),
        Index("ix_ingestion_runs_provider_started_at", "provider", "started_at"),
        {"schema": "market"},
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    job: Mapped[str] = mapped_column(String(64), nullable=False)
    params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    records_seen: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_inserted: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_unchanged: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    records_rejected: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    checkpoint: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    error: Mapped[str | None] = mapped_column(Text)


class IngestionDeadLetter(Base):
    __tablename__ = "ingestion_dead_letters"
    __table_args__ = {"schema": "market"}  # noqa: RUF012

    id: Mapped[uuid.UUID] = _uuid_pk()
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.ingestion_runs.id")
    )
    task_name: Mapped[str] = mapped_column(String(128), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    error: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = _now()


class MarketBar(Base):
    __tablename__ = "market_bars"
    __table_args__ = (
        UniqueConstraint(
            "instrument_id",
            "interval",
            "bar_date",
            "provider",
            "revision",
            name="uq_market_bars_key",
        ),
        CheckConstraint("price_basis IN ('RAW','PROVIDER_UNSPECIFIED')", name="price_basis"),
        CheckConstraint("quality_status IN ('VALID','SUSPECT','INVALID')", name="quality_status"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        Index("ix_market_bars_lookup", "instrument_id", "interval", "bar_date"),
        {"schema": "market"},
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    instrument_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.instruments.id"), nullable=False
    )
    interval: Mapped[str] = mapped_column(String(8), nullable=False)
    bar_date: Mapped[date] = mapped_column(Date, nullable=False)
    event_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    open: Mapped[Decimal | None] = mapped_column(PRICE)
    high: Mapped[Decimal | None] = mapped_column(PRICE)
    low: Mapped[Decimal | None] = mapped_column(PRICE)
    close: Mapped[Decimal | None] = mapped_column(PRICE)
    adjusted_close: Mapped[Decimal | None] = mapped_column(PRICE)
    volume: Mapped[Decimal | None] = mapped_column(QTY)
    price_basis: Mapped[str] = mapped_column(String(24), nullable=False)
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    content_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    raw_object_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.raw_objects.id")
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    availability_basis: Mapped[str] = mapped_column(String(24), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    quality_status: Mapped[str] = mapped_column(String(8), nullable=False)
    quality_flags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class QuoteSnapshot(Base):
    __tablename__ = "quote_snapshots"
    __table_args__ = (
        UniqueConstraint("instrument_id", "provider", "market_time", name="uq_quote_snapshots_key"),
        CheckConstraint("quality_status IN ('VALID','SUSPECT','INVALID')", name="quality_status"),
        Index("ix_quote_snapshots_lookup", "instrument_id", "market_time"),
        {"schema": "market"},
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    instrument_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.instruments.id"), nullable=False
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    price: Mapped[Decimal | None] = mapped_column(PRICE)
    day_open: Mapped[Decimal | None] = mapped_column(PRICE)
    day_high: Mapped[Decimal | None] = mapped_column(PRICE)
    day_low: Mapped[Decimal | None] = mapped_column(PRICE)
    previous_close: Mapped[Decimal | None] = mapped_column(PRICE)
    change_pct: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    volume: Mapped[Decimal | None] = mapped_column(QTY)
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="BRL")
    market_time: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    delay_seconds: Mapped[int] = mapped_column(Integer, nullable=False)
    raw_object_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.raw_objects.id")
    )
    quality_status: Mapped[str] = mapped_column(String(8), nullable=False)
    quality_flags: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    is_demo: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)


class DataQualityIssue(Base):
    __tablename__ = "data_quality_issues"
    __table_args__ = (
        UniqueConstraint("fingerprint", name="uq_data_quality_issues_fingerprint"),
        CheckConstraint("severity IN ('INFO','WARNING','ERROR')", name="severity"),
        Index("ix_data_quality_issues_instrument", "instrument_id", "detected_at"),
        {"schema": "market"},
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    fingerprint: Mapped[str] = mapped_column(String(64), nullable=False)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.ingestion_runs.id")
    )
    instrument_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.instruments.id")
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    rule_code: Mapped[str] = mapped_column(String(48), nullable=False)
    severity: Mapped[str] = mapped_column(String(8), nullable=False)
    bar_date: Mapped[date | None] = mapped_column(Date)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    detected_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class Filing(Base):
    """Documentos CVM (DFP/ITR): metadados, versão e disponibilidade point-in-time."""

    __tablename__ = "filings"
    __table_args__ = (
        UniqueConstraint("category", "protocol_id", name="uq_filings_category_protocol_id"),
        Index("ix_filings_issuer_reference", "issuer_id", "reference_date"),
        {"schema": "research"},
    )

    id: Mapped[uuid.UUID] = _uuid_pk()
    issuer_id: Mapped[uuid.UUID] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.issuers.id"), nullable=False
    )
    category: Mapped[str] = mapped_column(String(8), nullable=False)
    reference_date: Mapped[date] = mapped_column(Date, nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    protocol_id: Mapped[str] = mapped_column(String(32), nullable=False)
    received_date: Mapped[date] = mapped_column(Date, nullable=False)
    published_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    availability_basis: Mapped[str] = mapped_column(String(24), nullable=False)
    document_url: Mapped[str | None] = mapped_column(Text)
    source_url: Mapped[str] = mapped_column(Text, nullable=False)
    raw_object_id: Mapped[uuid.UUID | None] = mapped_column(
        PG_UUID(as_uuid=True), ForeignKey("market.raw_objects.id")
    )
    ingested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
