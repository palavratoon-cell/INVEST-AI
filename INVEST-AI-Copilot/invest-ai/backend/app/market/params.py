from __future__ import annotations

from datetime import datetime

from app.core.errors import ApiError
from app.core.time import utc_now


def resolve_as_of(as_of: datetime | None) -> datetime:
    """`as_of` explícito deve ter fuso e não pode estar no futuro (não se conhece o futuro)."""
    now = utc_now()
    if as_of is None:
        return now
    if as_of.tzinfo is None:
        raise ApiError(
            422, "AS_OF_NAIVE", "as_of deve incluir fuso horário (ex.: 2026-12-11T20:00:00Z)."
        )
    if as_of > now:
        raise ApiError(422, "AS_OF_FUTURE", "as_of não pode estar no futuro.")
    return as_of
