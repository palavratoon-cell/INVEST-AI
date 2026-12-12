"""Parser do arquivo COTAHIST da B3 (importação por arquivo fornecido pelo usuário).

Layout oficial: "Layout do Arquivo de Cotações Históricas" (B3, revisão 02, 05/10/2020):
registro 00 (header), 01 (cotações, 245 colunas), 99 (trailer com total de registros).
O hub público da B3 veda coleta automatizada: este módulo NÃO baixa nada, só lê arquivo local.
Preços são NUMERIC (11)V99 e convertidos com Decimal — nunca float. Não ajustado por proventos.
"""

from __future__ import annotations

import zipfile
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path

from app.providers.base import ContractError
from app.providers.brapi import bar_event_time
from app.providers.candidates import PRICE_BASIS_RAW, BarCandidate

PROVIDER = "B3_COTAHIST"
RECORD_LEN = 245
MARKET_CASH = "010"
MARKET_FRACTIONAL = "020"

_TYPE_BY_ESPECI_PREFIX = {"ON": "STOCK", "PN": "STOCK", "PR": "STOCK", "UNT": "UNIT", "CI": "ETF"}


@dataclass
class CotahistStats:
    lines: int = 0
    accepted: int = 0
    filtered_out: int = 0
    rejected: int = 0
    reference_year: int | None = None
    generated_on: date | None = None
    errors: list[str] = field(default_factory=list)


def _field(line: str, start: int, end: int) -> str:
    """Posições 1-based inclusivas, exatamente como no layout oficial."""
    return line[start - 1 : end]


def _price(line: str, start: int, end: int, factor: int) -> Decimal:
    return Decimal(int(_field(line, start, end))) / Decimal(100) / Decimal(factor)


def asset_type_from_especi(especi: str) -> str:
    token = especi.strip().split(" ")[0].upper()
    for prefix, asset_type in _TYPE_BY_ESPECI_PREFIX.items():
        if token.startswith(prefix):
            return asset_type
    return "OTHER"


def parse_record(line: str) -> tuple[BarCandidate, str, str, str]:
    """Interpreta um registro 01. Retorna (barra, TPMERC, CODBDI, tipo de ativo)."""
    if len(line) != RECORD_LEN:
        raise ValueError(f"registro com {len(line)} colunas (esperado {RECORD_LEN})")
    bar_date = datetime.strptime(_field(line, 3, 10), "%Y%m%d").replace(tzinfo=UTC).date()
    factor = int(_field(line, 211, 217)) or 1
    ticker = _field(line, 13, 24).strip().upper()
    if not ticker:
        raise ValueError("CODNEG vazio")
    bar = BarCandidate(
        ticker=ticker,
        bar_date=bar_date,
        event_time=bar_event_time(bar_date),
        open=_price(line, 57, 69, factor),
        high=_price(line, 70, 82, factor),
        low=_price(line, 83, 95, factor),
        close=_price(line, 109, 121, factor),
        adjusted_close=None,
        volume=Decimal(int(_field(line, 153, 170))),
        price_basis=PRICE_BASIS_RAW,
        provider=PROVIDER,
        isin=_field(line, 231, 242).strip() or None,
        name=_field(line, 28, 39).strip() or None,
    )
    return (
        bar,
        _field(line, 25, 27),
        _field(line, 11, 12),
        asset_type_from_especi(_field(line, 40, 49)),
    )


def iter_cotahist(
    lines: Iterator[str],
    stats: CotahistStats,
    *,
    markets: frozenset[str] = frozenset({MARKET_CASH}),
    bdi_codes: frozenset[str] = frozenset({"02"}),
    asset_types: frozenset[str] = frozenset({"STOCK", "UNIT", "ETF"}),
) -> Iterator[tuple[BarCandidate, str]]:
    """Gera (barra, tipo de ativo). Valida header e total do trailer (arquivo íntegro)."""
    trailer_total: int | None = None
    first = True
    for raw_line in lines:
        line = raw_line.rstrip("\r\n")
        if not line:
            continue
        stats.lines += 1
        record_type = line[:2]
        if first:
            first = False
            if record_type != "00" or "COTAHIST" not in line[2:15]:
                raise ContractError("COTAHIST: header (registro 00) ausente ou inválido")
            stats.reference_year = (
                int(_field(line, 12, 15)) if _field(line, 12, 15).isdigit() else None
            )
            gen = _field(line, 24, 31)
            stats.generated_on = (
                datetime.strptime(gen, "%Y%m%d").replace(tzinfo=UTC).date()
                if gen.isdigit()
                else None
            )
            continue
        if record_type == "99":
            total = _field(line, 32, 42)
            trailer_total = int(total) if total.isdigit() else None
            continue
        if record_type != "01":
            stats.rejected += 1
            stats.errors.append(f"linha {stats.lines}: tipo de registro {record_type!r}")
            continue
        try:
            bar, tpmerc, bdi, asset_type = parse_record(line)
        except (ValueError, ArithmeticError) as exc:
            stats.rejected += 1
            stats.errors.append(f"linha {stats.lines}: {exc}")
            continue
        if tpmerc not in markets or bdi not in bdi_codes or asset_type not in asset_types:
            stats.filtered_out += 1
            continue
        stats.accepted += 1
        yield bar, asset_type
    if trailer_total is None:
        raise ContractError(
            "COTAHIST: trailer (registro 99) ausente — arquivo possivelmente truncado"
        )
    if trailer_total != stats.lines:
        raise ContractError(
            f"COTAHIST: trailer informa {trailer_total} registros, lidos {stats.lines}"
        )


def read_cotahist_path(path: Path) -> Iterator[str]:
    """Lê .TXT ou .ZIP (com um .TXT dentro), em latin-1 como publicado pela B3."""
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as zf:
            names = [n for n in zf.namelist() if n.lower().endswith(".txt")]
            if len(names) != 1:
                raise ContractError("COTAHIST: o ZIP deve conter exatamente um arquivo .TXT")
            with zf.open(names[0]) as fh:
                for raw in fh:
                    yield raw.decode("latin-1")
    else:
        with path.open("r", encoding="latin-1", newline="") as fh:
            yield from fh
