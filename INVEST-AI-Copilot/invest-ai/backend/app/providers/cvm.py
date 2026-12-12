"""Adapter CVM Dados Abertos (público, sem token). Endpoints verificados em 11/12/2026:

- /dados/CIA_ABERTA/CAD/DADOS/cad_cia_aberta.csv  (cadastro de companhias abertas)
- /dados/CIA_ABERTA/DOC/{DFP|ITR}/DADOS/{dfp|itr}_cia_aberta_AAAA.zip → `<cat>_cia_aberta_AAAA.csv`
  (metadados do documento: ID_DOC, VERSAO, DT_REFER, DT_RECEB, LINK_DOC)
- /dados/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_AAAA.zip → `..._valor_mobiliario_AAAA.csv`
  (ticker ↔ CNPJ com início/fim de negociação)

CSV em ISO-8859-1 separado por ';'. Lotes podem atrasar: não assumir publicação diária.
"""

from __future__ import annotations

import csv
import io
import zipfile
from datetime import date

from app.providers.base import ContractError, HttpFetcher
from app.providers.brapi import FetchResult
from app.providers.candidates import FilingCandidate, InstrumentCandidate, IssuerCandidate

PROVIDER = "CVM"
LICENSE_SCOPE = "CVM Dados Abertos (dados públicos, licença aberta do portal)"
CATEGORIES = ("DFP", "ITR")

_ISSUER_COLS = {"CNPJ_CIA", "DENOM_SOCIAL", "CD_CVM", "SIT", "SETOR_ATIV"}
_FILING_COLS = {"CNPJ_CIA", "DT_REFER", "VERSAO", "ID_DOC", "DT_RECEB", "LINK_DOC"}
_LISTING_COLS = {
    "CNPJ_Companhia",
    "Versao",
    "Nome_Empresarial",
    "Valor_Mobiliario",
    "Codigo_Negociacao",
    "Mercado",
    "Data_Inicio_Negociacao",
    "Data_Fim_Negociacao",
}


def _reader(content: bytes, required: set[str], what: str) -> csv.DictReader[str]:
    text = io.StringIO(content.decode("latin-1"), newline="")
    reader = csv.DictReader(text, delimiter=";")
    missing = required - set(reader.fieldnames or [])
    if missing:
        raise ContractError(f"CVM: colunas ausentes em {what}: {', '.join(sorted(missing))}")
    return reader


def _date_or_none(value: str | None) -> date | None:
    value = (value or "").strip()
    return date.fromisoformat(value) if value else None


def _zip_member(content: bytes, name: str) -> bytes:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            matches = [n for n in zf.namelist() if n.lower() == name.lower()]
            if not matches:
                raise ContractError(f"CVM: arquivo {name} ausente no ZIP")
            return zf.read(matches[0])
    except zipfile.BadZipFile as exc:
        raise ContractError("CVM: ZIP inválido ou truncado") from exc


class CvmProvider:
    name = PROVIDER

    def __init__(self, fetcher: HttpFetcher, base_url: str) -> None:
        self._fetcher = fetcher
        self._base = base_url.rstrip("/")

    def fetch_issuers(self) -> FetchResult[IssuerCandidate]:
        raw = self._fetcher.get(
            f"{self._base}/dados/CIA_ABERTA/CAD/DADOS/cad_cia_aberta.csv", kind="cadastro"
        )
        best: dict[str, tuple[str, IssuerCandidate]] = {}
        skipped = 0
        for row in _reader(raw.body, _ISSUER_COLS, "cadastro"):
            cnpj = (row["CNPJ_CIA"] or "").strip()
            if not cnpj:
                skipped += 1
                continue
            candidate = IssuerCandidate(
                cnpj=cnpj,
                cvm_code=(row["CD_CVM"] or "").strip() or None,
                legal_name=(row["DENOM_SOCIAL"] or "").strip(),
                trade_name=(row.get("DENOM_COMERC") or "").strip() or None,
                sector=(row["SETOR_ATIV"] or "").strip() or None,
                cvm_status=(row["SIT"] or "").strip() or None,
            )
            # O cadastro repete o CNPJ (uma linha por responsável): escolha determinística pela
            # situação mais recente (DT_INI_SIT); empate mantém a primeira linha.
            since = (row.get("DT_INI_SIT") or "").strip()
            if cnpj not in best or since > best[cnpj][0]:
                best[cnpj] = (since, candidate)
            else:
                skipped += 1
        return FetchResult(raw=raw, items=[c for _, c in best.values()], skipped=skipped)

    def fetch_filings(self, year: int, category: str) -> FetchResult[FilingCandidate]:
        if category not in CATEGORIES:
            raise ValueError(f"categoria inválida: {category}")
        low = category.lower()
        raw = self._fetcher.get(
            f"{self._base}/dados/CIA_ABERTA/DOC/{category}/DADOS/{low}_cia_aberta_{year}.zip",
            kind=f"filings_{low}",
        )
        index = _zip_member(raw.body, f"{low}_cia_aberta_{year}.csv")
        items: list[FilingCandidate] = []
        skipped = 0
        for row in _reader(index, _FILING_COLS, f"{category} {year}"):
            try:
                items.append(
                    FilingCandidate(
                        cnpj=row["CNPJ_CIA"].strip(),
                        category=category,
                        reference_date=date.fromisoformat(row["DT_REFER"].strip()),
                        version=int(row["VERSAO"]),
                        protocol_id=row["ID_DOC"].strip(),
                        received_date=date.fromisoformat(row["DT_RECEB"].strip()),
                        document_url=(row["LINK_DOC"] or "").strip() or None,
                    )
                )
            except (ValueError, KeyError, AttributeError):
                skipped += 1
        return FetchResult(raw=raw, items=items, skipped=skipped)

    def fetch_listings(self, year: int) -> FetchResult[InstrumentCandidate]:
        """FCA: valores mobiliários negociados em bolsa, com vigência do ticker."""
        raw = self._fetcher.get(
            f"{self._base}/dados/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_{year}.zip",
            kind="fca",
        )
        content = _zip_member(raw.body, f"fca_cia_aberta_valor_mobiliario_{year}.csv")
        latest: dict[tuple[str, str], tuple[int, InstrumentCandidate]] = {}
        skipped = 0
        for row in _reader(content, _LISTING_COLS, f"FCA {year}"):
            ticker = (row["Codigo_Negociacao"] or "").strip().upper()
            if (row["Mercado"] or "").strip() != "Bolsa" or not ticker:
                skipped += 1
                continue
            kind = (row["Valor_Mobiliario"] or "").lower()
            if "unit" in kind:
                asset_type = "UNIT"
            elif "bdr" in kind:
                asset_type = "BDR"
            elif "ordin" in kind or "preferenc" in kind:
                asset_type = "STOCK"
            else:
                skipped += 1
                continue
            try:
                version = int(row["Versao"])
                candidate = InstrumentCandidate(
                    ticker=ticker,
                    name=(row["Nome_Empresarial"] or "").strip(),
                    asset_type=asset_type,
                    sector=None,
                    is_active=_date_or_none(row["Data_Fim_Negociacao"]) is None,
                    currency="BRL",
                    source=PROVIDER,
                    cnpj=(row["CNPJ_Companhia"] or "").strip(),
                    valid_from=_date_or_none(row["Data_Inicio_Negociacao"]),
                    valid_to=_date_or_none(row["Data_Fim_Negociacao"]),
                )
            except ValueError:
                skipped += 1
                continue
            key = (candidate.cnpj or "", ticker)
            if key not in latest or version > latest[key][0]:
                latest[key] = (version, candidate)  # mantém a versão mais recente do FCA
        return FetchResult(raw=raw, items=[c for _, c in latest.values()], skipped=skipped)
