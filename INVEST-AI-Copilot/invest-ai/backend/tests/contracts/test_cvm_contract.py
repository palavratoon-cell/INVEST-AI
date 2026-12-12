"""Contratos do adapter CVM com arquivos SINTÉTICOS no formato real (CSV latin-1, ';')."""

from __future__ import annotations

import io
import random
import zipfile
from datetime import date

import httpx
import pytest

from app.providers.base import ContractError, HttpFetcher
from app.providers.cvm import CvmProvider

CADASTRO = (
    "CNPJ_CIA;DENOM_SOCIAL;DENOM_COMERC;DT_REG;DT_CONST;DT_CANCEL;MOTIVO_CANCEL;SIT;DT_INI_SIT;"
    "CD_CVM;SETOR_ATIV;TP_MERC\n"
    "11.111.111/0001-11;DEMO AÇÕES S.A.;DEMO;2000-01-01;1999-01-01;;;ATIVO;2000-01-01;"
    "99991;Energia Elétrica;BOLSA\n"
    ";SEM CNPJ;;;;;;;;1;X;\n"
)
DFP_INDEX = (
    "CNPJ_CIA;DT_REFER;VERSAO;DENOM_CIA;CD_CVM;CATEG_DOC;ID_DOC;DT_RECEB;LINK_DOC\n"
    "11.111.111/0001-11;2025-12-31;1;DEMO AÇÕES S.A.;99991;DFP;900001;2026-03-10;http://example.invalid/1\n"
    "11.111.111/0001-11;2025-12-31;2;DEMO AÇÕES S.A.;99991;DFP;900002;2026-04-02;http://example.invalid/2\n"
    "11.111.111/0001-11;data-ruim;1;DEMO;99991;DFP;900003;2026-04-02;\n"
)
FCA = (
    "CNPJ_Companhia;Data_Referencia;Versao;ID_Documento;Nome_Empresarial;Valor_Mobiliario;"
    "Sigla_Classe_Acao_Preferencial;Classe_Acao_Preferencial;Codigo_Negociacao;"
    "Composicao_BDR_Unit;Mercado;Sigla_Entidade_Administradora;Entidade_Administradora;"
    "Data_Inicio_Negociacao;Data_Fim_Negociacao;Segmento;Data_Inicio_Listagem;Data_Fim_Listagem\n"
    "11.111.111/0001-11;2026-01-01;1;1;DEMO AÇÕES S.A.;Ações Ordinárias;;;DEMO3;;Bolsa;B3;B3;"
    "2006-05-31;;Novo Mercado;1977-07-20;\n"
    "11.111.111/0001-11;2026-01-01;2;2;DEMO AÇÕES S.A.;Ações Ordinárias;;;DEMO3;;Bolsa;B3;B3;"
    "2006-05-31;;Novo Mercado;1977-07-20;\n"
    "11.111.111/0001-11;2026-01-01;1;1;DEMO AÇÕES S.A.;Ações Preferenciais;;;DEMO4;;Bolsa;B3;B3;"
    "2006-05-31;2025-06-30;Novo Mercado;1977-07-20;\n"
    "11.111.111/0001-11;2026-01-01;1;1;DEMO AÇÕES S.A.;Debêntures;;;DEB123;;Bolsa;B3;B3;"
    "2006-05-31;;;;\n"
    "11.111.111/0001-11;2026-01-01;1;1;DEMO AÇÕES S.A.;Units;;;DEMO11;;Balcão;B3;B3;;;;;\n"
)


def zip_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content.encode("latin-1"))
    return buf.getvalue()


def provider(body: bytes, status: int = 200) -> tuple[CvmProvider, list[httpx.Request]]:
    calls: list[httpx.Request] = []

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(status, content=body)

    fetcher = HttpFetcher(
        httpx.Client(transport=httpx.MockTransport(respond)),
        "CVM",
        sleep=lambda _s: None,
        rng=random.Random(1),  # noqa: S311
    )
    return CvmProvider(fetcher, "https://dados.cvm.gov.br"), calls


def test_issuers_latin1_decoding_and_skips_rows_without_cnpj() -> None:
    p, calls = provider(CADASTRO.encode("latin-1"))
    result = p.fetch_issuers()
    assert calls[0].url.path == "/dados/CIA_ABERTA/CAD/DADOS/cad_cia_aberta.csv"
    (issuer,) = result.items
    assert issuer.legal_name == "DEMO AÇÕES S.A." and issuer.cvm_code == "99991"
    assert issuer.sector == "Energia Elétrica" and issuer.cvm_status == "ATIVO"
    assert result.skipped == 1


def test_issuers_duplicate_cnpj_picks_latest_situation_deterministically() -> None:
    header = "CNPJ_CIA;DENOM_SOCIAL;DENOM_COMERC;SIT;DT_INI_SIT;CD_CVM;SETOR_ATIV\n"
    old = "22.222.222/0001-22;DEMO ANTIGA;;ATIVO;2010-01-01;1;Setor A\n"
    new = "22.222.222/0001-22;DEMO NOVA;;CANCELADA;2020-01-01;1;Setor A\n"
    for body in (header + old + new, header + new + old):
        p, _ = provider(body.encode("latin-1"))
        (issuer,) = p.fetch_issuers().items
        assert issuer.legal_name == "DEMO NOVA" and issuer.cvm_status == "CANCELADA"


def test_issuers_missing_columns_is_contract_error() -> None:
    p, _ = provider(b"CNPJ_CIA;OUTRA\n1;2\n")
    with pytest.raises(ContractError, match="colunas ausentes"):
        p.fetch_issuers()


def test_filings_index_versions_and_invalid_rows() -> None:
    body = zip_bytes({"dfp_cia_aberta_2025.csv": DFP_INDEX, "dfp_cia_aberta_DRE_con_2025.csv": "x"})
    p, calls = provider(body)
    result = p.fetch_filings(2025, "DFP")
    assert calls[0].url.path == "/dados/CIA_ABERTA/DOC/DFP/DADOS/dfp_cia_aberta_2025.zip"
    assert [(f.version, f.protocol_id) for f in result.items] == [(1, "900001"), (2, "900002")]
    assert result.items[0].received_date == date(2026, 3, 10)
    assert result.skipped == 1


def test_filings_invalid_category_or_corrupt_zip() -> None:
    p, _ = provider(b"not a zip")
    with pytest.raises(ContractError, match="ZIP"):
        p.fetch_filings(2025, "ITR")
    with pytest.raises(ValueError, match="categoria"):
        p.fetch_filings(2025, "XYZ")
    p2, _ = provider(zip_bytes({"other.csv": "x"}))
    with pytest.raises(ContractError, match="ausente"):
        p2.fetch_filings(2025, "DFP")


def test_fca_listings_keep_latest_version_and_trading_validity() -> None:
    body = zip_bytes({"fca_cia_aberta_valor_mobiliario_2026.csv": FCA})
    p, _ = provider(body)
    result = p.fetch_listings(2026)
    by_ticker = {i.ticker: i for i in result.items}
    assert set(by_ticker) == {"DEMO3", "DEMO4"}  # dedupe por versão; debênture e balcão fora
    assert by_ticker["DEMO3"].is_active and by_ticker["DEMO3"].valid_from == date(2006, 5, 31)
    assert by_ticker["DEMO4"].is_active is False and by_ticker["DEMO4"].valid_to == date(
        2025, 6, 30
    )
    assert by_ticker["DEMO3"].cnpj == "11.111.111/0001-11"
    assert result.skipped == 2
