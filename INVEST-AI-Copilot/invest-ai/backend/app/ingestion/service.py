"""Persistência de ingestão: instrumentos, barras, cotações, emissores e filings (spec 3.2).

Princípios: idempotência (reprocessar não duplica), revisões versionadas sem apagar a original,
`available_at` point-in-time e qualidade registrada em cada observação.
"""

from __future__ import annotations

import hashlib
import itertools
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.core.time import SAO_PAULO, utc_now
from app.data_quality import rules
from app.data_quality.rules import QualityIssueData
from app.db.models.market import (
    DataQualityIssue,
    Filing,
    IngestionRun,
    Instrument,
    Issuer,
    MarketBar,
    QuoteSnapshot,
    RawObject,
    TickerHistory,
)
from app.ingestion.raw_store import RawStore
from app.providers.base import RawResponse
from app.providers.candidates import (
    BarCandidate,
    FilingCandidate,
    InstrumentCandidate,
    IssuerCandidate,
    QuoteCandidate,
)

PRICE_Q = Decimal("1e-8")
QTY_Q = Decimal("1e-4")
AVAIL_OBSERVED = "OBSERVED"
AVAIL_ESTIMATED = "ESTIMATED_LAG"
AVAIL_REVISION = "OBSERVED_REVISION"
AVAIL_NEXT_DAY = "NEXT_DAY_START_SP"
INTERVAL_1D = "1d"


def _q(value: Decimal | None, quantum: Decimal) -> Decimal | None:
    return None if value is None else value.quantize(quantum)


def _dec_text(value: Decimal | None) -> str:
    return "" if value is None else format(value, "f")


@dataclass
class BatchStats:
    seen: int = 0
    inserted: int = 0
    unchanged: int = 0
    rejected: int = 0
    revisions: int = 0
    issues: int = 0
    details: dict[str, Any] = field(default_factory=dict)

    def add(self, other: BatchStats) -> None:
        self.seen += other.seen
        self.inserted += other.inserted
        self.unchanged += other.unchanged
        self.rejected += other.rejected
        self.revisions += other.revisions
        self.issues += other.issues


class IngestionService:
    def __init__(
        self,
        session: Session,
        raw_store: RawStore,
        *,
        availability_lag: timedelta = timedelta(hours=12),
        divergence_tolerance_pct: Decimal = Decimal("0.5"),
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.session = session
        self.raw_store = raw_store
        self.availability_lag = availability_lag
        self.divergence_tolerance = divergence_tolerance_pct / Decimal(100)
        self.clock = clock

    # ------------------------------------------------------------------ runs & raw
    def start_run(self, provider: str, job: str, params: dict[str, Any]) -> IngestionRun:
        run = IngestionRun(
            provider=provider,
            job=job,
            params=params,
            status="RUNNING",
            started_at=self.clock(),
        )
        self.session.add(run)
        self.session.commit()
        return run

    def finish_run(
        self,
        run: IngestionRun,
        status: str,
        stats: BatchStats | None = None,
        *,
        error: str | None = None,
        checkpoint: dict[str, Any] | None = None,
    ) -> None:
        run.status = status
        run.finished_at = self.clock()
        run.error = error
        if stats is not None:
            run.records_seen = stats.seen
            run.records_inserted = stats.inserted
            run.records_unchanged = stats.unchanged
            run.records_rejected = stats.rejected
        if checkpoint is not None:
            run.checkpoint = checkpoint
        self.session.commit()

    def register_raw(self, raw: RawResponse) -> uuid.UUID:
        path = self.raw_store.put(raw.provider, raw.sha256, raw.body)
        stmt = (
            pg_insert(RawObject)
            .values(
                id=uuid.uuid4(),
                provider=raw.provider,
                kind=raw.kind,
                source_url=raw.url,
                sha256=raw.sha256,
                size_bytes=len(raw.body),
                storage_path=path,
                content_type=raw.content_type,
                fetched_at=raw.fetched_at,
                request_meta=raw.request_meta,
            )
            .on_conflict_do_nothing(index_elements=["provider", "kind", "sha256"])
            .returning(RawObject.id)
        )
        raw_id = self.session.execute(stmt).scalar()
        if raw_id is None:
            raw_id = self.session.execute(
                select(RawObject.id).where(
                    RawObject.provider == raw.provider,
                    RawObject.kind == raw.kind,
                    RawObject.sha256 == raw.sha256,
                )
            ).scalar_one()
        return raw_id

    # ------------------------------------------------------------------ instruments
    def resolve_instrument(
        self,
        *,
        ticker: str,
        asset_type: str,
        name: str,
        source: str,
        seen_on: date,
        isin: str | None = None,
        sector: str | None = None,
        is_active: bool = True,
        is_demo: bool = False,
        issuer_id: uuid.UUID | None = None,
        valid_to: date | None = None,
    ) -> Instrument:
        ticker = ticker.strip().upper()
        instrument: Instrument | None = None
        if isin:
            instrument = self.session.scalar(select(Instrument).where(Instrument.isin == isin))
        if instrument is None:
            candidates = self.session.scalars(
                select(Instrument)
                .where(Instrument.ticker == ticker, Instrument.is_demo == is_demo)
                .order_by(Instrument.created_at)
            ).all()
            for cand in candidates:
                # Mesmo ticker com ISIN diferente = outro papel (ticker reutilizado).
                if isin and cand.isin and cand.isin != isin:
                    continue
                instrument = cand
                break
        if instrument is None:
            instrument = Instrument(
                id=uuid.uuid4(),
                ticker=ticker,
                isin=isin,
                issuer_id=issuer_id,
                asset_type=asset_type,
                name=name,
                sector=sector,
                currency="BRL",
                is_active=is_active,
                is_tracked=False,
                is_demo=is_demo,
                source=source,
            )
            self.session.add(instrument)
            self.session.flush()
        else:
            if isin and instrument.isin is None:
                instrument.isin = isin
            if issuer_id and instrument.issuer_id is None:
                instrument.issuer_id = issuer_id
            if sector and not instrument.sector:
                instrument.sector = sector
            if instrument.name in ("", None) or instrument.name == instrument.ticker:
                instrument.name = name
            if instrument.asset_type == "OTHER" and asset_type != "OTHER":
                instrument.asset_type = asset_type
        self._note_ticker(instrument, ticker, seen_on, source, valid_to)
        return instrument

    def _note_ticker(
        self,
        instrument: Instrument,
        ticker: str,
        seen_on: date,
        source: str,
        valid_to: date | None,
    ) -> None:
        rows = list(
            self.session.scalars(
                select(TickerHistory)
                .where(TickerHistory.instrument_id == instrument.id)
                .order_by(TickerHistory.valid_from)
            )
        )
        existing = [r for r in rows if r.ticker == ticker]
        if existing:
            # A vigência mais antiga observada prevalece (importações fora de ordem).
            first = min(existing, key=lambda r: r.valid_from)
            if seen_on < first.valid_from:
                first.valid_from = seen_on
        else:
            row = TickerHistory(
                id=uuid.uuid4(),
                instrument_id=instrument.id,
                ticker=ticker,
                valid_from=seen_on,
                source=source,
            )
            self.session.add(row)
            rows.append(row)
        self.session.flush()
        ordered = sorted((r for r in rows if r.valid_from is not None), key=lambda r: r.valid_from)
        for current, nxt in itertools.pairwise(ordered):
            current.valid_to = nxt.valid_from - timedelta(days=1)
        last = ordered[-1]
        last.valid_to = valid_to if last.ticker == ticker and valid_to else last.valid_to
        instrument.ticker = last.ticker
        self.session.flush()

    # ------------------------------------------------------------------ bars
    def _availability(
        self, event_time: datetime, ingested_at: datetime, revision: int
    ) -> tuple[datetime, str]:
        if revision > 1:
            return ingested_at, AVAIL_REVISION
        estimated = event_time + self.availability_lag
        if ingested_at <= estimated:
            return max(ingested_at, event_time), AVAIL_OBSERVED
        return estimated, AVAIL_ESTIMATED

    def ingest_bars(
        self,
        instrument: Instrument,
        bars: Sequence[BarCandidate],
        *,
        raw_id: uuid.UUID | None,
        run: IngestionRun | None,
        provider: str,
        is_demo: bool = False,
    ) -> BatchStats:
        stats = BatchStats(seen=len(bars))
        if not bars:
            return stats
        now = self.clock()
        today = now.astimezone(SAO_PAULO).date()

        by_date: dict[date, BarCandidate] = {}
        dup_issues: list[QualityIssueData] = []
        for bar in sorted(bars, key=lambda b: b.bar_date):
            if bar.bar_date in by_date:
                dup_issues.append(
                    QualityIssueData(
                        "DUPLICATE_IN_PAYLOAD",
                        rules.SEVERITY_WARNING,
                        "candle duplicado no mesmo payload; o último foi mantido",
                        bar.bar_date,
                    )
                )
            by_date[bar.bar_date] = bar
        ordered = [by_date[d] for d in sorted(by_date)]
        first_date, last_date = ordered[0].bar_date, ordered[-1].bar_date

        latest: dict[date, tuple[int, str]] = {}
        for bar_date, revision, content_hash in self.session.execute(
            select(MarketBar.bar_date, MarketBar.revision, MarketBar.content_hash).where(
                MarketBar.instrument_id == instrument.id,
                MarketBar.interval == INTERVAL_1D,
                MarketBar.provider == provider,
                MarketBar.bar_date >= first_date,
                MarketBar.bar_date <= last_date,
            )
        ):
            if bar_date not in latest or revision > latest[bar_date][0]:
                latest[bar_date] = (revision, content_hash)

        prev_close = self.session.scalar(
            select(MarketBar.close)
            .where(
                MarketBar.instrument_id == instrument.id,
                MarketBar.interval == INTERVAL_1D,
                MarketBar.bar_date < first_date,
                MarketBar.quality_status != "INVALID",
                MarketBar.close.is_not(None),
            )
            .order_by(MarketBar.bar_date.desc(), MarketBar.revision.desc())
            .limit(1)
        )

        rows: list[dict[str, Any]] = []
        issue_rows: list[tuple[QualityIssueData, str]] = []
        for bar in ordered:
            o, h, low, c = (
                _q(bar.open, PRICE_Q),
                _q(bar.high, PRICE_Q),
                _q(bar.low, PRICE_Q),
                _q(bar.close, PRICE_Q),
            )
            adj, vol = _q(bar.adjusted_close, PRICE_Q), _q(bar.volume, QTY_Q)
            normalized = BarCandidate(
                ticker=bar.ticker,
                bar_date=bar.bar_date,
                event_time=bar.event_time,
                open=o,
                high=h,
                low=low,
                close=c,
                adjusted_close=adj,
                volume=vol,
                price_basis=bar.price_basis,
                provider=bar.provider,
            )
            issues = rules.evaluate_bar(normalized, today=today, previous_close=prev_close)
            status = rules.status_from_issues(issues)
            content_hash = hashlib.sha256(
                "|".join(
                    [_dec_text(x) for x in (o, h, low, c, adj, vol)] + [bar.price_basis]
                ).encode()
            ).hexdigest()

            known = latest.get(bar.bar_date)
            if known is not None and known[1] == content_hash:
                stats.unchanged += 1
            else:
                revision = 1 if known is None else known[0] + 1
                available_at, basis = self._availability(bar.event_time, now, revision)
                rows.append(
                    {
                        "id": uuid.uuid4(),
                        "instrument_id": instrument.id,
                        "interval": INTERVAL_1D,
                        "bar_date": bar.bar_date,
                        "event_time": bar.event_time,
                        "open": o,
                        "high": h,
                        "low": low,
                        "close": c,
                        "adjusted_close": adj,
                        "volume": vol,
                        "price_basis": bar.price_basis,
                        "provider": provider,
                        "revision": revision,
                        "content_hash": content_hash,
                        "raw_object_id": raw_id,
                        "published_at": None,
                        "available_at": available_at,
                        "availability_basis": basis,
                        "ingested_at": now,
                        "quality_status": status.value,
                        "quality_flags": [i.rule_code for i in issues],
                        "is_demo": is_demo,
                    }
                )
                stats.inserted += 1
                if revision > 1:
                    stats.revisions += 1
                if status is rules.QualityStatus.INVALID:
                    stats.rejected += 1
                issue_rows.extend(
                    (i, content_hash) for i in issues if i.severity != rules.SEVERITY_INFO
                )
            if c is not None and status is not rules.QualityStatus.INVALID:
                prev_close = c

        if rows:
            self.session.execute(pg_insert(MarketBar), rows)
        issue_rows.extend((i, "payload") for i in dup_issues)
        issue_rows.extend(
            (i, "series") for i in rules.evaluate_series_gaps([b.bar_date for b in ordered])
        )
        stats.issues += self._record_issues(issue_rows, instrument.id, provider, run, now)
        stats.issues += self._check_divergence(instrument, provider, ordered, run, now)
        self.session.flush()
        return stats

    def _record_issues(
        self,
        issues: Sequence[tuple[QualityIssueData, str]],
        instrument_id: uuid.UUID | None,
        provider: str,
        run: IngestionRun | None,
        now: datetime,
    ) -> int:
        if not issues:
            return 0
        values = []
        for issue, salt in issues:
            fingerprint = hashlib.sha256(
                f"{provider}|{instrument_id}|{issue.rule_code}|{issue.bar_date}|{salt}".encode()
            ).hexdigest()
            values.append(
                {
                    "id": uuid.uuid4(),
                    "fingerprint": fingerprint,
                    "run_id": run.id if run else None,
                    "instrument_id": instrument_id,
                    "provider": provider,
                    "rule_code": issue.rule_code,
                    "severity": issue.severity,
                    "bar_date": issue.bar_date,
                    "message": issue.message,
                    "context": {},
                    "detected_at": now,
                }
            )
        result = self.session.execute(
            pg_insert(DataQualityIssue)
            .on_conflict_do_nothing(index_elements=["fingerprint"])
            .returning(DataQualityIssue.id),
            values,
        )
        return len(result.fetchall())

    def _check_divergence(
        self,
        instrument: Instrument,
        provider: str,
        bars: Sequence[BarCandidate],
        run: IngestionRun | None,
        now: datetime,
    ) -> int:
        """Compara fechamentos BRUTOS entre provedores; não substitui nada silenciosamente."""
        mine = {b.bar_date: b for b in bars if b.price_basis == "RAW" and b.close}
        if not mine:
            return 0
        others = self.session.execute(
            select(MarketBar.bar_date, MarketBar.provider, MarketBar.close, MarketBar.revision)
            .where(
                MarketBar.instrument_id == instrument.id,
                MarketBar.interval == INTERVAL_1D,
                MarketBar.provider != provider,
                MarketBar.price_basis == "RAW",
                MarketBar.bar_date.in_(list(mine)),
                MarketBar.quality_status != "INVALID",
            )
            .order_by(MarketBar.revision)
        ).all()
        latest_other: dict[tuple[date, str], Decimal] = {}
        for bar_date, other_provider, close, _rev in others:
            if close is not None:
                latest_other[(bar_date, other_provider)] = close
        issues: list[tuple[QualityIssueData, str]] = []
        for (bar_date, other_provider), other_close in latest_other.items():
            mine_close = mine[bar_date].close
            if mine_close is None or other_close == 0:
                continue
            diff = abs(mine_close - other_close) / other_close
            if diff > self.divergence_tolerance:
                issues.append(
                    (
                        QualityIssueData(
                            "PROVIDER_DIVERGENCE",
                            rules.SEVERITY_WARNING,
                            f"fechamento diverge de {other_provider} em {diff:.2%} "
                            f"({mine_close} vs {other_close})",
                            bar_date,
                        ),
                        other_provider,
                    )
                )
        return self._record_issues(issues, instrument.id, provider, run, now)

    # ------------------------------------------------------------------ quotes
    def ingest_quote(
        self,
        instrument: Instrument,
        quote: QuoteCandidate,
        *,
        raw_id: uuid.UUID | None,
        run: IngestionRun | None,
        is_demo: bool = False,
    ) -> BatchStats:
        stats = BatchStats(seen=1)
        now = self.clock()
        issues = rules.evaluate_quote(quote, now=now)
        status = rules.status_from_issues(issues)
        exists = self.session.scalar(
            select(QuoteSnapshot.id).where(
                QuoteSnapshot.instrument_id == instrument.id,
                QuoteSnapshot.provider == quote.provider,
                QuoteSnapshot.market_time == quote.market_time,
            )
        )
        if exists is not None:
            stats.unchanged = 1
            return stats
        delay = max(0, int((now - quote.market_time).total_seconds()))
        self.session.execute(
            pg_insert(QuoteSnapshot),
            [
                {
                    "id": uuid.uuid4(),
                    "instrument_id": instrument.id,
                    "provider": quote.provider,
                    "price": _q(quote.price, PRICE_Q),
                    "day_open": _q(quote.day_open, PRICE_Q),
                    "day_high": _q(quote.day_high, PRICE_Q),
                    "day_low": _q(quote.day_low, PRICE_Q),
                    "previous_close": _q(quote.previous_close, PRICE_Q),
                    "change_pct": quote.change_pct,
                    "volume": _q(quote.volume, QTY_Q),
                    "currency": quote.currency,
                    "market_time": quote.market_time,
                    "available_at": now,
                    "ingested_at": now,
                    "delay_seconds": delay,
                    "raw_object_id": raw_id,
                    "quality_status": status.value,
                    "quality_flags": [i.rule_code for i in issues],
                    "is_demo": is_demo,
                }
            ],
        )
        stats.inserted = 1
        if status is rules.QualityStatus.INVALID:
            stats.rejected = 1
        stats.issues += self._record_issues(
            [(i, quote.market_time.isoformat()) for i in issues],
            instrument.id,
            quote.provider,
            run,
            now,
        )
        return stats

    # ------------------------------------------------------------------ CVM
    def ingest_issuers(self, issuers: Sequence[IssuerCandidate]) -> BatchStats:
        stats = BatchStats(seen=len(issuers))
        existing = {
            i.cnpj: i for i in self.session.scalars(select(Issuer).where(Issuer.cnpj.is_not(None)))
        }
        now = self.clock()
        for cand in issuers:
            current = existing.get(cand.cnpj)
            if current is None:
                issuer = Issuer(
                    id=uuid.uuid4(),
                    cnpj=cand.cnpj,
                    cvm_code=cand.cvm_code,
                    legal_name=cand.legal_name,
                    trade_name=cand.trade_name,
                    sector=cand.sector,
                    cvm_status=cand.cvm_status,
                    source="CVM",
                    created_at=now,
                    updated_at=now,
                )
                self.session.add(issuer)
                existing[cand.cnpj] = issuer
                stats.inserted += 1
                continue
            changed = False
            for attr, value in (
                ("cvm_code", cand.cvm_code),
                ("legal_name", cand.legal_name),
                ("trade_name", cand.trade_name),
                ("sector", cand.sector),
                ("cvm_status", cand.cvm_status),
            ):
                if value and getattr(current, attr) != value:
                    setattr(current, attr, value)
                    changed = True
            if changed:
                current.updated_at = now
                stats.inserted += 1  # contado como atualização
            else:
                stats.unchanged += 1
        self.session.flush()
        return stats

    def ingest_listings(
        self, listings: Sequence[InstrumentCandidate], *, seen_on: date
    ) -> BatchStats:
        """FCA: vincula ticker ↔ emissor (CNPJ) com vigência. Não cria emissor inexistente."""
        stats = BatchStats(seen=len(listings))
        issuers = {
            i.cnpj: i.id
            for i in self.session.execute(select(Issuer.cnpj, Issuer.id)).all()
            if i.cnpj
        }
        for cand in listings:
            issuer_id = issuers.get(cand.cnpj or "")
            if issuer_id is None:
                stats.rejected += 1
                continue
            before = self.session.scalar(
                select(func.count()).select_from(Instrument).where(Instrument.ticker == cand.ticker)
            )
            self.resolve_instrument(
                ticker=cand.ticker,
                asset_type=cand.asset_type,
                name=cand.name,
                source=cand.source,
                seen_on=cand.valid_from or seen_on,
                is_active=cand.is_active,
                issuer_id=issuer_id,
                valid_to=cand.valid_to,
            )
            if before:
                stats.unchanged += 1
            else:
                stats.inserted += 1
        self.session.flush()
        return stats

    def ingest_filings(
        self,
        filings: Sequence[FilingCandidate],
        *,
        raw_id: uuid.UUID | None,
        source_url: str,
    ) -> BatchStats:
        stats = BatchStats(seen=len(filings))
        issuers = {
            i.cnpj: i.id
            for i in self.session.execute(select(Issuer.cnpj, Issuer.id)).all()
            if i.cnpj
        }
        now = self.clock()
        values: list[dict[str, Any]] = []
        for f in filings:
            issuer_id = issuers.get(f.cnpj)
            if issuer_id is None:
                stats.rejected += 1
                continue
            # DT_RECEB traz só a data: disponibilidade = início do dia seguinte (America/Sao_Paulo),
            # aproximação conservadora documentada.
            next_day = datetime.combine(
                f.received_date + timedelta(days=1), time(0, 0), tzinfo=SAO_PAULO
            )
            published = datetime.combine(f.received_date, time(23, 59, 59), tzinfo=SAO_PAULO)
            values.append(
                {
                    "id": uuid.uuid4(),
                    "issuer_id": issuer_id,
                    "category": f.category,
                    "reference_date": f.reference_date,
                    "version": f.version,
                    "protocol_id": f.protocol_id,
                    "received_date": f.received_date,
                    "published_at": published.astimezone(UTC),
                    "available_at": next_day.astimezone(UTC),
                    "availability_basis": AVAIL_NEXT_DAY,
                    "document_url": f.document_url,
                    "source_url": source_url,
                    "raw_object_id": raw_id,
                    "ingested_at": now,
                }
            )
        for i in range(0, len(values), 2000):
            chunk = values[i : i + 2000]
            result = self.session.execute(
                pg_insert(Filing)
                .on_conflict_do_nothing(index_elements=["category", "protocol_id"])
                .returning(Filing.id),
                chunk,
            )
            stats.inserted += len(result.fetchall())
        stats.unchanged = len(values) - stats.inserted
        self.session.flush()
        return stats
