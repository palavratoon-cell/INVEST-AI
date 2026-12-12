"""Regras de qualidade de dados (spec 3.2). Funções puras e determinísticas, sem I/O.

Severidade → status: ERROR → INVALID (bloqueia consumo), WARNING → SUSPECT (sinalizado),
INFO → VALID. Ausência de candle nunca vira zero e nada é interpolado.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from app.providers.candidates import (
    PRICE_BASIS_UNSPECIFIED,
    BarCandidate,
    QuoteCandidate,
)

SEVERITY_INFO = "INFO"
SEVERITY_WARNING = "WARNING"
SEVERITY_ERROR = "ERROR"

SCALE_JUMP_RATIO = Decimal(5)
GAP_WARNING_MISSING_WEEKDAYS = 5
FUTURE_TOLERANCE = timedelta(minutes=5)


class QualityStatus(StrEnum):
    VALID = "VALID"
    SUSPECT = "SUSPECT"
    INVALID = "INVALID"


class Freshness(StrEnum):
    FRESH = "FRESH"
    STALE = "STALE"
    EMPTY = "EMPTY"


@dataclass(frozen=True)
class QualityIssueData:
    rule_code: str
    severity: str
    message: str
    bar_date: date | None = None


def status_from_issues(issues: Sequence[QualityIssueData]) -> QualityStatus:
    severities = {i.severity for i in issues}
    if SEVERITY_ERROR in severities:
        return QualityStatus.INVALID
    if SEVERITY_WARNING in severities:
        return QualityStatus.SUSPECT
    return QualityStatus.VALID


def evaluate_bar(
    bar: BarCandidate, *, today: date, previous_close: Decimal | None = None
) -> list[QualityIssueData]:
    issues: list[QualityIssueData] = []
    d = bar.bar_date

    def add(code: str, severity: str, message: str) -> None:
        issues.append(QualityIssueData(code, severity, message, d))

    if bar.bar_date > today:
        add("FUTURE_BAR", SEVERITY_ERROR, f"candle com data futura ({bar.bar_date})")
    if bar.close is None:
        add("MISSING_CLOSE", SEVERITY_ERROR, "fechamento ausente")
        return issues

    ohlc = {"open": bar.open, "high": bar.high, "low": bar.low, "close": bar.close}
    present = {k: v for k, v in ohlc.items() if v is not None}
    if any(v <= 0 for v in present.values()):
        add("PRICE_NON_POSITIVE", SEVERITY_ERROR, "preço zero ou negativo")
    if len(present) < 4:
        add(
            "INCOMPLETE_OHLC",
            SEVERITY_WARNING,
            "OHLC incompleto (ex.: índice com apenas fechamento)",
        )
    elif not (
        bar.high is not None
        and bar.low is not None
        and bar.open is not None
        and bar.high >= max(bar.open, bar.close, bar.low)
        and bar.low <= min(bar.open, bar.close, bar.high)
    ):
        add("OHLC_INCOHERENT", SEVERITY_ERROR, "máxima/mínima incoerentes com abertura/fechamento")

    if bar.volume is not None:
        if bar.volume < 0:
            add("NEGATIVE_VOLUME", SEVERITY_ERROR, "volume negativo")
        elif bar.volume == 0:
            add("ZERO_VOLUME", SEVERITY_WARNING, "volume zero com preço informado")

    if previous_close is not None and previous_close > 0 and bar.close > 0:
        ratio = bar.close / previous_close
        if ratio > SCALE_JUMP_RATIO or ratio < 1 / SCALE_JUMP_RATIO:
            add(
                "SCALE_JUMP",
                SEVERITY_WARNING,
                f"variação extrema vs. fechamento anterior (razão {ratio:.4f}): "
                "possível split/grupamento não ajustado ou erro de escala",
            )

    if bar.price_basis == PRICE_BASIS_UNSPECIFIED:
        add(
            "PRICE_BASIS_UNSPECIFIED",
            SEVERITY_INFO,
            "provedor não informa se OHLC é bruto ou ajustado; não usar como preço de ordem",
        )
    return issues


def _weekdays_between(a: date, b: date) -> int:
    """Dias úteis (seg-sex) estritamente entre a e b, sem calendário de feriados B3."""
    count = 0
    cur = a + timedelta(days=1)
    while cur < b:
        if cur.weekday() < 5:
            count += 1
        cur += timedelta(days=1)
    return count


def evaluate_series_gaps(dates: Sequence[date]) -> list[QualityIssueData]:
    """Lacunas longas na série. Feriados isolados (< 5 dias úteis) não são reportados."""
    issues: list[QualityIssueData] = []
    ordered = sorted(set(dates))
    for prev, cur in itertools.pairwise(ordered):
        missing = _weekdays_between(prev, cur)
        if missing >= GAP_WARNING_MISSING_WEEKDAYS:
            issues.append(
                QualityIssueData(
                    "DATA_GAP",
                    SEVERITY_WARNING,
                    f"{missing} dias úteis sem candle entre {prev} e {cur}",
                    cur,
                )
            )
    return issues


def evaluate_quote(quote: QuoteCandidate, *, now: datetime) -> list[QualityIssueData]:
    issues: list[QualityIssueData] = []

    def add(code: str, severity: str, message: str) -> None:
        issues.append(QualityIssueData(code, severity, message, None))

    if quote.price is None:
        add("MISSING_PRICE", SEVERITY_ERROR, "preço ausente")
    elif quote.price <= 0:
        add("PRICE_NON_POSITIVE", SEVERITY_ERROR, "preço zero ou negativo")
    if quote.market_time > now + FUTURE_TOLERANCE:
        add("FUTURE_TIMESTAMP", SEVERITY_ERROR, "horário da cotação no futuro")
    if quote.day_high is not None and quote.day_low is not None and quote.day_high < quote.day_low:
        add("OHLC_INCOHERENT", SEVERITY_ERROR, "máxima do dia menor que a mínima")
    if quote.volume is not None and quote.volume < 0:
        add("NEGATIVE_VOLUME", SEVERITY_ERROR, "volume negativo")
    return issues


def freshness_of(
    last_bar_date: date | None, today: date, max_age_days: int
) -> tuple[Freshness, int | None]:
    """Frescor por dias corridos (aproximação sem calendário B3; padrão cobre fim de semana)."""
    if last_bar_date is None:
        return Freshness.EMPTY, None
    age = (today - last_bar_date).days
    return (Freshness.FRESH if age <= max_age_days else Freshness.STALE), age
