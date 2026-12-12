"""Orquestração dos jobs de ingestão: ciclo de vida do run, checkpoint, falhas e DLQ."""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any

from app.core.time import SAO_PAULO
from app.db.models.market import IngestionDeadLetter, IngestionRun
from app.ingestion.service import BatchStats, IngestionService
from app.providers import b3_cotahist
from app.providers.base import ProviderAuthError, ProviderError
from app.providers.brapi import BrapiProvider
from app.providers.cvm import CvmProvider

logger = logging.getLogger(__name__)

NO_TOKEN_MESSAGE = (
    "BRAPI_TOKEN ausente: ingestão BRAPI não executada (modo DEMO). Nenhum dado inventado."  # noqa: S105
)


@dataclass
class JobResult:
    run_id: uuid.UUID
    status: str
    stats: BatchStats
    message: str | None = None


BodyFn = Callable[[IngestionRun], tuple[BatchStats, dict[str, Any], str]]


class IngestionJobs:
    def __init__(
        self,
        service: IngestionService,
        *,
        brapi: BrapiProvider | None,
        cvm: CvmProvider | None,
        brapi_enabled: bool,
    ) -> None:
        self.service = service
        self.brapi = brapi
        self.cvm = cvm
        self.brapi_enabled = brapi_enabled

    # ------------------------------------------------------------------ infra
    def _execute(self, provider: str, job: str, params: dict[str, Any], body: BodyFn) -> JobResult:
        svc = self.service
        run = svc.start_run(provider, job, params)
        try:
            stats, checkpoint, status = body(run)
            svc.session.commit()
        except Exception as exc:
            svc.session.rollback()
            svc.finish_run(run, "FAILED", error=f"{type(exc).__name__}: {exc}"[:2000])
            raise
        svc.finish_run(run, status, stats, checkpoint=checkpoint)
        return JobResult(run.id, status, stats)

    def _skipped(self, provider: str, job: str, params: dict[str, Any], message: str) -> JobResult:
        run = self.service.start_run(provider, job, params)
        self.service.finish_run(run, "SKIPPED", BatchStats(), error=message)
        return JobResult(run.id, "SKIPPED", BatchStats(), message)

    def record_dead_letter(self, task_name: str, payload: dict[str, Any], error: str) -> None:
        self.service.session.rollback()
        self.service.session.add(
            IngestionDeadLetter(
                id=uuid.uuid4(),
                run_id=None,
                task_name=task_name,
                payload=payload,
                error=error[:2000],
                created_at=self.service.clock(),
            )
        )
        self.service.session.commit()

    # ------------------------------------------------------------------ BRAPI
    def sync_brapi_instruments(self) -> JobResult:
        brapi = self.brapi
        if brapi is None:
            raise ProviderAuthError("BRAPI não configurado")
        today = self.service.clock().astimezone(SAO_PAULO).date()

        def body(run: IngestionRun) -> tuple[BatchStats, dict[str, Any], str]:
            stats = BatchStats()
            pages = 0
            for page in brapi.fetch_instruments():
                pages += 1
                self.service.register_raw(page.raw)
                for cand in page.items:
                    stats.seen += 1
                    self.service.resolve_instrument(
                        ticker=cand.ticker,
                        asset_type=cand.asset_type,
                        name=cand.name,
                        source=cand.source,
                        seen_on=today,
                        sector=cand.sector,
                        is_active=cand.is_active,
                    )
                    stats.inserted += 1
                stats.rejected += page.skipped
            return stats, {"pages": pages}, "SUCCEEDED"

        return self._execute("BRAPI", "instruments", {}, body)

    def ingest_brapi_bars(self, tickers: Sequence[str], start: date, end: date) -> JobResult:
        params = {"tickers": list(tickers), "start": start.isoformat(), "end": end.isoformat()}
        if not self.brapi_enabled or self.brapi is None:
            return self._skipped("BRAPI", "eod_bars", params, NO_TOKEN_MESSAGE)
        brapi = self.brapi

        def body(run: IngestionRun) -> tuple[BatchStats, dict[str, Any], str]:
            total = BatchStats()
            completed: list[str] = []
            failed: dict[str, str] = {}
            for ticker in tickers:
                try:
                    result = brapi.fetch_bars(ticker, start, end)
                    raw_id = self.service.register_raw(result.raw)
                    if not result.items:
                        failed[ticker] = "sem candles no período"
                        continue
                    instrument = self._instrument_for_ticker(ticker, start)
                    stats = self.service.ingest_bars(
                        instrument, result.items, raw_id=raw_id, run=run, provider="BRAPI"
                    )
                    self.service.session.commit()
                except ProviderError as exc:
                    self.service.session.rollback()
                    failed[ticker] = f"{type(exc).__name__}: {exc}"[:300]
                    continue
                total.add(stats)
                completed.append(ticker)
            status = "SUCCEEDED" if not failed else ("PARTIAL" if completed else "FAILED")
            return total, {"completed": completed, "failed": failed}, status

        return self._execute("BRAPI", "eod_bars", params, body)

    def ingest_brapi_quotes(self, tickers: Sequence[str]) -> JobResult:
        params = {"tickers": list(tickers)}
        if not self.brapi_enabled or self.brapi is None:
            return self._skipped("BRAPI", "quotes", params, NO_TOKEN_MESSAGE)
        brapi = self.brapi

        def body(run: IngestionRun) -> tuple[BatchStats, dict[str, Any], str]:
            total = BatchStats()
            failed: dict[str, str] = {}
            completed: list[str] = []
            for i in range(0, len(tickers), brapi.max_symbols):
                chunk = list(tickers[i : i + brapi.max_symbols])
                try:
                    results = brapi.fetch_quote(chunk)
                except ProviderError as exc:
                    self.service.session.rollback()
                    for t in chunk:
                        failed[t] = f"{type(exc).__name__}: {exc}"[:300]
                    continue
                for res in results:
                    raw_id = self.service.register_raw(res.raw)
                    for quote in res.items:
                        instrument = self._instrument_for_ticker(
                            quote.ticker, quote.market_time.astimezone(SAO_PAULO).date()
                        )
                        total.add(
                            self.service.ingest_quote(instrument, quote, raw_id=raw_id, run=run)
                        )
                        completed.append(quote.ticker)
                self.service.session.commit()
            status = "SUCCEEDED" if not failed else ("PARTIAL" if completed else "FAILED")
            return total, {"completed": completed, "failed": failed}, status

        return self._execute("BRAPI", "quotes", params, body)

    def _instrument_for_ticker(self, ticker: str, seen_on: date) -> Any:
        # Ticker fora do cadastro entra como OTHER até `sync_brapi_instruments` classificá-lo.
        return self.service.resolve_instrument(
            ticker=ticker, asset_type="OTHER", name=ticker, source="BRAPI", seen_on=seen_on
        )

    # ------------------------------------------------------------------ CVM
    def sync_cvm_issuers(self) -> JobResult:
        cvm = self._require_cvm()

        def body(run: IngestionRun) -> tuple[BatchStats, dict[str, Any], str]:
            result = cvm.fetch_issuers()
            self.service.register_raw(result.raw)
            stats = self.service.ingest_issuers(result.items)
            stats.rejected += result.skipped
            return stats, {"sha256": result.raw.sha256}, "SUCCEEDED"

        return self._execute("CVM", "issuers", {}, body)

    def sync_cvm_listings(self, year: int) -> JobResult:
        cvm = self._require_cvm()
        today = self.service.clock().astimezone(SAO_PAULO).date()

        def body(run: IngestionRun) -> tuple[BatchStats, dict[str, Any], str]:
            result = cvm.fetch_listings(year)
            self.service.register_raw(result.raw)
            stats = self.service.ingest_listings(result.items, seen_on=today)
            stats.rejected += result.skipped
            return stats, {"sha256": result.raw.sha256, "year": year}, "SUCCEEDED"

        return self._execute("CVM", "listings", {"year": year}, body)

    def sync_cvm_filings(self, year: int, category: str) -> JobResult:
        cvm = self._require_cvm()

        def body(run: IngestionRun) -> tuple[BatchStats, dict[str, Any], str]:
            result = cvm.fetch_filings(year, category)
            raw_id = self.service.register_raw(result.raw)
            stats = self.service.ingest_filings(
                result.items, raw_id=raw_id, source_url=result.raw.url
            )
            stats.rejected += result.skipped
            return stats, {"sha256": result.raw.sha256}, "SUCCEEDED"

        return self._execute("CVM", f"filings_{category.lower()}", {"year": year}, body)

    def _require_cvm(self) -> CvmProvider:
        if self.cvm is None:
            raise ProviderError("CVM não configurado")
        return self.cvm

    # ------------------------------------------------------------------ COTAHIST
    def import_cotahist(self, path: Path, *, chunk_size: int = 50_000) -> JobResult:
        """Importa arquivo COTAHIST fornecido pelo usuário (idempotente por hash/conteúdo)."""
        from app.providers.base import RawResponse, sha256_hex

        if not path.is_file():
            raise ProviderError(f"arquivo COTAHIST não encontrado: {path.name}")
        content = path.read_bytes()
        raw = RawResponse(
            provider=b3_cotahist.PROVIDER,
            kind="cotahist",
            url=f"file://{path.name}",
            body=content,
            sha256=sha256_hex(content),
            fetched_at=self.service.clock(),
            status_code=200,
            content_type="application/octet-stream",
            request_meta={"file_name": path.name},
        )

        def body(run: IngestionRun) -> tuple[BatchStats, dict[str, Any], str]:
            raw_id = self.service.register_raw(raw)
            parse_stats = b3_cotahist.CotahistStats()
            groups: dict[tuple[str, str | None], list[Any]] = {}
            types: dict[tuple[str, str | None], str] = {}
            names: dict[tuple[str, str | None], str] = {}
            for bar, asset_type in b3_cotahist.iter_cotahist(
                b3_cotahist.read_cotahist_path(path), parse_stats
            ):
                key = (bar.ticker, bar.isin)
                groups.setdefault(key, []).append(bar)
                types[key] = asset_type
                names[key] = bar.name or bar.ticker
            total = BatchStats(seen=parse_stats.accepted, rejected=parse_stats.rejected)
            for key, bars in groups.items():
                ticker, isin = key
                first = min(b.bar_date for b in bars)
                instrument = self.service.resolve_instrument(
                    ticker=ticker,
                    asset_type=types[key],
                    name=names[key],
                    source=b3_cotahist.PROVIDER,
                    seen_on=first,
                    isin=isin,
                )
                stats = self.service.ingest_bars(
                    instrument,
                    bars,
                    raw_id=raw_id,
                    run=run,
                    provider=b3_cotahist.PROVIDER,
                )
                total.inserted += stats.inserted
                total.unchanged += stats.unchanged
                total.rejected += stats.rejected
                total.revisions += stats.revisions
                self.service.session.commit()
            checkpoint = {
                "file": path.name,
                "sha256": raw.sha256,
                "lines": parse_stats.lines,
                "filtered_out": parse_stats.filtered_out,
                "parse_errors": parse_stats.errors[:20],
                "reference_year": parse_stats.reference_year,
            }
            status = "PARTIAL" if parse_stats.rejected else "SUCCEEDED"
            return total, checkpoint, status

        return self._execute(b3_cotahist.PROVIDER, "cotahist_import", {"file": path.name}, body)
