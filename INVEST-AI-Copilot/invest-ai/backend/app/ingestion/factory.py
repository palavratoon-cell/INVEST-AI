"""Construção das dependências de ingestão a partir da configuração."""

from __future__ import annotations

from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.heartbeat import get_redis
from app.ingestion.cache import RedisResponseCache
from app.ingestion.jobs import IngestionJobs
from app.ingestion.raw_store import RawStore
from app.ingestion.service import IngestionService
from app.providers.base import HttpFetcher
from app.providers.brapi import BrapiProvider
from app.providers.cvm import CvmProvider

USER_AGENT = "invest-ai/0.2 (pesquisa pessoal; PAPER/DEMO)"


def build_service(session: Session, settings: Settings) -> IngestionService:
    return IngestionService(
        session,
        RawStore(Path(settings.raw_storage_dir)),
        availability_lag=timedelta(hours=settings.eod_availability_lag_hours),
        divergence_tolerance_pct=Decimal(str(settings.divergence_tolerance_pct)),
    )


def build_jobs(
    session: Session, settings: Settings, *, use_cache: bool = True
) -> tuple[IngestionJobs, httpx.Client]:
    """Retorna os jobs e o cliente HTTP (o chamador deve fechá-lo)."""
    client = httpx.Client(
        timeout=settings.http_timeout_seconds,
        follow_redirects=False,
        headers={"User-Agent": USER_AGENT},
    )
    cache = RedisResponseCache(get_redis()) if use_cache else None
    service = build_service(session, settings)
    brapi_fetcher = HttpFetcher(client, "BRAPI", cache=cache)
    cvm_fetcher = HttpFetcher(client, "CVM")  # arquivos grandes: sem cache em Redis
    brapi = BrapiProvider(
        brapi_fetcher,
        settings.brapi_base_url,
        settings.brapi_token_value,
        include_raw=settings.brapi_include_raw,
        max_symbols_per_call=settings.brapi_max_symbols_per_call,
    )
    jobs = IngestionJobs(
        service,
        brapi=brapi,
        cvm=CvmProvider(cvm_fetcher, settings.cvm_base_url),
        brapi_enabled=settings.data_source_mode.value == "PROVIDER",
    )
    return jobs, client
