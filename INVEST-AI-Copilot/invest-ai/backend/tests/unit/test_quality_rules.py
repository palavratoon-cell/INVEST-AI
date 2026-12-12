from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal

from app.data_quality import rules
from app.providers.candidates import (
    PRICE_BASIS_RAW,
    PRICE_BASIS_UNSPECIFIED,
    BarCandidate,
    QuoteCandidate,
)

D = Decimal
TODAY = date(2026, 12, 11)


def bar(**kw: object) -> BarCandidate:
    base: dict[str, object] = {
        "ticker": "DEMO3",
        "bar_date": date(2026, 12, 10),
        "event_time": datetime.fromisoformat("2026-12-10T21:00:00+00:00"),
        "open": D("10"),
        "high": D("11"),
        "low": D("9.5"),
        "close": D("10.5"),
        "adjusted_close": None,
        "volume": D("1000"),
        "price_basis": PRICE_BASIS_RAW,
        "provider": "DEMO",
    }
    base.update(kw)
    return BarCandidate(**base)  # type: ignore[arg-type]


def codes(issues: list[rules.QualityIssueData]) -> set[str]:
    return {i.rule_code for i in issues}


def test_clean_bar_is_valid() -> None:
    issues = rules.evaluate_bar(bar(), today=TODAY)
    assert issues == []
    assert rules.status_from_issues(issues) is rules.QualityStatus.VALID


def test_high_below_low_is_invalid() -> None:
    issues = rules.evaluate_bar(bar(high=D("9"), low=D("9.5")), today=TODAY)
    assert "OHLC_INCOHERENT" in codes(issues)
    assert rules.status_from_issues(issues) is rules.QualityStatus.INVALID


def test_close_above_high_is_invalid() -> None:
    assert "OHLC_INCOHERENT" in codes(rules.evaluate_bar(bar(close=D("12")), today=TODAY))


def test_non_positive_price_negative_volume_and_future_date() -> None:
    assert "PRICE_NON_POSITIVE" in codes(rules.evaluate_bar(bar(low=D("0")), today=TODAY))
    assert "NEGATIVE_VOLUME" in codes(rules.evaluate_bar(bar(volume=D("-1")), today=TODAY))
    future = rules.evaluate_bar(bar(bar_date=date(2026, 12, 12)), today=TODAY)
    assert "FUTURE_BAR" in codes(future)
    assert rules.status_from_issues(future) is rules.QualityStatus.INVALID


def test_missing_close_is_invalid_not_zero() -> None:
    issues = rules.evaluate_bar(bar(close=None), today=TODAY)
    assert codes(issues) == {"MISSING_CLOSE"}
    assert rules.status_from_issues(issues) is rules.QualityStatus.INVALID


def test_index_style_bar_with_only_close_is_suspect() -> None:
    issues = rules.evaluate_bar(bar(open=None, high=None, low=None), today=TODAY)
    assert "INCOMPLETE_OHLC" in codes(issues)
    assert rules.status_from_issues(issues) is rules.QualityStatus.SUSPECT


def test_zero_volume_is_suspect() -> None:
    issues = rules.evaluate_bar(bar(volume=D("0")), today=TODAY)
    assert rules.status_from_issues(issues) is rules.QualityStatus.SUSPECT


def test_scale_jump_vs_previous_close_flagged() -> None:
    issues = rules.evaluate_bar(
        bar(open=D("1000"), high=D("1100"), low=D("950"), close=D("1050")),
        today=TODAY,
        previous_close=D("10.5"),
    )
    assert "SCALE_JUMP" in codes(issues)
    assert rules.status_from_issues(issues) is rules.QualityStatus.SUSPECT


def test_unspecified_price_basis_is_info_only() -> None:
    issues = rules.evaluate_bar(bar(price_basis=PRICE_BASIS_UNSPECIFIED), today=TODAY)
    assert codes(issues) == {"PRICE_BASIS_UNSPECIFIED"}
    assert rules.status_from_issues(issues) is rules.QualityStatus.VALID


def test_series_gap_reports_only_long_gaps() -> None:
    holiday = [date(2026, 12, 7), date(2026, 12, 9)]  # 1 dia útil faltando
    assert rules.evaluate_series_gaps(holiday) == []
    long_gap = [date(2026, 11, 2), date(2026, 11, 20)]  # 13 dias úteis faltando
    issues = rules.evaluate_series_gaps(long_gap)
    assert [i.rule_code for i in issues] == ["DATA_GAP"]


def test_freshness() -> None:
    assert rules.freshness_of(None, TODAY, 4) == (rules.Freshness.EMPTY, None)
    assert rules.freshness_of(date(2026, 12, 8), TODAY, 4) == (rules.Freshness.FRESH, 3)
    assert rules.freshness_of(date(2026, 12, 1), TODAY, 4) == (rules.Freshness.STALE, 10)


def test_quote_rules() -> None:
    now = datetime.fromisoformat("2026-12-11T21:00:00+00:00")
    good = QuoteCandidate(
        ticker="DEMO3",
        provider="DEMO",
        price=D("10"),
        day_open=D("10"),
        day_high=D("11"),
        day_low=D("9"),
        previous_close=D("10"),
        change_pct=D("0"),
        volume=D("5"),
        currency="BRL",
        market_time=now,
    )
    assert rules.evaluate_quote(good, now=now) == []
    future = QuoteCandidate(
        **{**good.__dict__, "market_time": datetime.fromisoformat("2026-12-12T21:00:00+00:00")}
    )
    assert "FUTURE_TIMESTAMP" in codes(rules.evaluate_quote(future, now=now))
    bad = QuoteCandidate(**{**good.__dict__, "price": None})
    assert (
        rules.status_from_issues(rules.evaluate_quote(bad, now=now)) is rules.QualityStatus.INVALID
    )
