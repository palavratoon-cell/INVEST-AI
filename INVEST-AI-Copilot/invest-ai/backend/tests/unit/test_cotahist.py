from __future__ import annotations

import io
import zipfile
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from app.providers import b3_cotahist
from app.providers.base import ContractError


def cotahist_line(
    *,
    day: str = "20261211",
    bdi: str = "02",
    ticker: str = "DEMO3",
    tpmerc: str = "010",
    nomres: str = "DEMO SA",
    especi: str = "ON",
    o: int = 2500,
    h: int = 2600,
    low: int = 2450,
    c: int = 2550,
    qty: int = 1_000_000,
    isin: str = "BRDEMOACNOR0",
    fatcot: int = 1,
) -> str:
    """Registro 01 sintético (DEMO) montado conforme o layout oficial de 245 colunas."""
    line = (
        "01"
        + day
        + bdi
        + f"{ticker:<12}"
        + tpmerc
        + f"{nomres:<12}"
        + f"{especi:<10}"
        + "   "  # PRAZOT
        + "R$  "  # MODREF
        + f"{o:013d}{h:013d}{low:013d}{(o + c) // 2:013d}{c:013d}{c:013d}{c:013d}"
        + "00010"  # TOTNEG
        + f"{qty:018d}"
        + f"{qty * c:018d}"
        + f"{0:013d}"  # PREEXE
        + "0"  # INDOPC
        + "99991231"  # DATVEN
        + f"{fatcot:07d}"
        + f"{0:013d}"  # PTOEXE
        + f"{isin:<12}"
        + "123"  # DISMES
    )
    assert len(line) == 245, len(line)
    return line


def header(year: int = 2026) -> str:
    return ("00" + f"COTAHIST.{year}" + "BOVESPA " + "20261212").ljust(245)


def trailer(total: int) -> str:
    return ("99" + "COTAHIST.2026" + "BOVESPA " + "20261212" + f"{total:011d}").ljust(245)


def build_file(records: list[str]) -> list[str]:
    return [header(), *records, trailer(len(records) + 2)]


def parse(
    lines: list[str], **kw: object
) -> tuple[list[tuple[object, str]], b3_cotahist.CotahistStats]:
    stats = b3_cotahist.CotahistStats()
    out = list(b3_cotahist.iter_cotahist(iter(lines), stats, **kw))  # type: ignore[arg-type]
    return out, stats


def test_parses_prices_as_exact_decimals_and_fields() -> None:
    rows, stats = parse(build_file([cotahist_line()]))
    ((bar, asset_type),) = rows
    assert asset_type == "STOCK"
    assert bar.ticker == "DEMO3"  # type: ignore[attr-defined]
    assert bar.bar_date == date(2026, 12, 11)  # type: ignore[attr-defined]
    assert bar.open == Decimal("25.00")  # type: ignore[attr-defined]
    assert bar.high == Decimal("26.00")  # type: ignore[attr-defined]
    assert bar.low == Decimal("24.50")  # type: ignore[attr-defined]
    assert bar.close == Decimal("25.50")  # type: ignore[attr-defined]
    assert bar.volume == Decimal(1_000_000)  # type: ignore[attr-defined]
    assert bar.isin == "BRDEMOACNOR0"  # type: ignore[attr-defined]
    assert bar.price_basis == "RAW"  # type: ignore[attr-defined]
    assert isinstance(bar.close, Decimal)  # type: ignore[attr-defined]
    assert stats.accepted == 1 and stats.reference_year == 2026


def test_filters_fractional_market_other_bdi_and_non_equity() -> None:
    records = [
        cotahist_line(ticker="DEMO3F", tpmerc="020"),
        cotahist_line(ticker="DEMO4", bdi="96"),
        cotahist_line(ticker="DEMO5", especi="OPC"),
        cotahist_line(ticker="DEMO11", especi="UNT N2"),
        cotahist_line(ticker="DEMO6"),
    ]
    rows, stats = parse(build_file(records))
    assert {r[0].ticker for r in rows} == {"DEMO11", "DEMO6"}  # type: ignore[attr-defined]
    assert dict((r[0].ticker, r[1]) for r in rows)["DEMO11"] == "UNIT"  # type: ignore[attr-defined]
    assert stats.filtered_out == 3


def test_fractional_market_can_be_enabled() -> None:
    rows, _ = parse(
        build_file([cotahist_line(ticker="DEMO3F", tpmerc="020", bdi="96")]),
        markets=frozenset({"010", "020"}),
        bdi_codes=frozenset({"02", "96"}),
    )
    assert len(rows) == 1


def test_quotation_factor_scales_prices() -> None:
    rows, _ = parse(build_file([cotahist_line(fatcot=1000)]))
    assert rows[0][0].close == Decimal("0.0255")  # type: ignore[attr-defined]


def test_malformed_record_is_rejected_not_fatal() -> None:
    bad = cotahist_line()[:200]
    good = cotahist_line(ticker="DEMO4")
    stats = b3_cotahist.CotahistStats()
    lines = [header(), bad, good, trailer(4)]
    rows = list(b3_cotahist.iter_cotahist(iter(lines), stats))
    assert len(rows) == 1
    assert stats.rejected == 1 and stats.errors


def test_missing_header_trailer_or_wrong_total_is_contract_error() -> None:
    with pytest.raises(ContractError, match="header"):
        parse([cotahist_line()])
    with pytest.raises(ContractError, match="trailer"):
        parse([header(), cotahist_line()])
    with pytest.raises(ContractError, match="trailer informa"):
        parse([header(), cotahist_line(), trailer(99)])


def test_reads_txt_and_zip_in_latin1(tmp_path: Path) -> None:
    lines = build_file([cotahist_line(nomres="AÇÃO TESTE")])
    txt = tmp_path / "COTAHIST_A2026.TXT"
    txt.write_bytes(("\r\n".join(lines) + "\r\n").encode("latin-1"))
    read = list(b3_cotahist.read_cotahist_path(txt))
    assert len(read) == 3

    zpath = tmp_path / "COTAHIST_A2026.zip"
    with zipfile.ZipFile(zpath, "w") as zf:
        zf.writestr("COTAHIST_A2026.TXT", "\r\n".join(lines).encode("latin-1"))
    assert len(list(b3_cotahist.read_cotahist_path(zpath))) == 3

    bad = tmp_path / "bad.zip"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("a.csv", "x")
    bad.write_bytes(buf.getvalue())
    with pytest.raises(ContractError):
        list(b3_cotahist.read_cotahist_path(bad))
