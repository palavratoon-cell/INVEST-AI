"""Utilitários de tempo: armazenamento em UTC, exibição em America/Sao_Paulo (spec 1)."""

from __future__ import annotations

from datetime import UTC, datetime
from zoneinfo import ZoneInfo

SAO_PAULO = ZoneInfo("America/Sao_Paulo")


def utc_now() -> datetime:
    return datetime.now(UTC)


def ensure_utc(value: datetime) -> datetime:
    """Rejeita datetimes naive: ambiguidade temporal é erro, não suposição."""
    if value.tzinfo is None:
        raise ValueError("datetime naive não é permitido; informe timezone explícito")
    return value.astimezone(UTC)
