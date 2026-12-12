"""Contratos contra os provedores REAIS (opt-in: LIVE_PROVIDER_TESTS=1). Somente leitura.

Valida que os adapters ainda entendem as respostas oficiais. BRAPI: usa os tickers liberados sem
chave pela própria documentação (PETR4, MGLU3, VALE3, ITUB4); com BRAPI_TOKEN também testa o token.
"""

from __future__ import annotations

import os
from datetime import date, timedelta

import httpx
import pytest

from app.providers.base import HttpFetcher
from app.providers.brapi import BrapiProvider
from app.providers.cvm import CvmProvider

pytestmark = pytest.mark.live


@pytest.fixture
def client() -> httpx.Client:
    return httpx.Client(timeout=120, headers={"User-Agent": "invest-ai-contract-tests/0.2"})


def anonymous_brapi(client: httpx.Client) -> BrapiProvider:
    token = os.environ.get("BRAPI_TOKEN") or None
    provider = BrapiProvider(HttpFetcher(client, "BRAPI"), "https://brapi.dev", token)
    if token is None:
        # Tickers gratuitos documentados funcionam sem chave; só para este teste de contrato.
        provider._headers = lambda *, required: {"Accept": "application/json"}  # type: ignore[method-assign]
    return provider


def test_brapi_tickers_contract(client: httpx.Client) -> None:
    pages = anonymous_brapi(client).fetch_instruments()
    items = [i for p in pages for i in p.items]
    assert items and all(i.ticker and i.asset_type for i in items)
    assert any(i.ticker == "PETR4" for i in items)


def test_brapi_historical_and_quote_contract_for_free_ticker(client: httpx.Client) -> None:
    provider = anonymous_brapi(client)
    end = date.today()
    bars = provider.fetch_bars("PETR4", end - timedelta(days=15), end).items
    assert bars and all(b.close is not None and b.bar_date <= end for b in bars)
    assert all(b.event_time.tzinfo is not None for b in bars)
    (page,) = provider.fetch_quote(["PETR4"])
    assert page.items[0].ticker == "PETR4" and page.items[0].price is not None


def test_cvm_cadastro_listings_and_filings_contract(client: httpx.Client) -> None:
    cvm = CvmProvider(HttpFetcher(client, "CVM"), "https://dados.cvm.gov.br")
    issuers = cvm.fetch_issuers()
    assert len(issuers.items) > 1000 and any(i.cvm_code for i in issuers.items)
    listings = cvm.fetch_listings(
        date.today().year - 1 if date.today().month < 3 else date.today().year
    )
    assert any(i.ticker == "PETR4" for i in listings.items)
    filings = cvm.fetch_filings(date.today().year - 1, "DFP")
    assert filings.items and all(f.protocol_id and f.version >= 1 for f in filings.items)
