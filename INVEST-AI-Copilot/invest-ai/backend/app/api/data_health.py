"""GET /data-health — saúde, cobertura e atraso dos dados (RF22)."""

from __future__ import annotations

from datetime import timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.db import get_session
from app.core.time import SAO_PAULO, utc_now
from app.db.models.market import (
    DataQualityIssue,
    IngestionDeadLetter,
    IngestionRun,
    Instrument,
    MarketBar,
)
from app.market.schemas import (
    Coverage,
    DataHealthResponse,
    ProviderHealth,
    QualityIssueOut,
    RunOut,
)

router = APIRouter(tags=["data-health"])

PROVIDERS = ("BRAPI", "CVM", "B3_COTAHIST")


@router.get("/data-health", response_model=DataHealthResponse)
def data_health(
    session: Annotated[Session, Depends(get_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> DataHealthResponse:
    now = utc_now()
    today = now.astimezone(SAO_PAULO).date()
    configured = {
        "BRAPI": settings.brapi_token_value is not None,
        "CVM": True,
        "B3_COTAHIST": True,  # depende de arquivo fornecido pelo usuário
    }

    providers: list[ProviderHealth] = []
    for name in PROVIDERS:
        last = session.scalar(
            select(IngestionRun)
            .where(IngestionRun.provider == name)
            .order_by(IngestionRun.started_at.desc())
            .limit(1)
        )
        last_ok = session.scalar(
            select(func.max(IngestionRun.finished_at)).where(
                IngestionRun.provider == name, IngestionRun.status == "SUCCEEDED"
            )
        )
        failed = session.scalar(
            select(func.count())
            .select_from(IngestionRun)
            .where(
                IngestionRun.provider == name,
                IngestionRun.status == "FAILED",
                IngestionRun.started_at >= now - timedelta(hours=24),
            )
        )
        providers.append(
            ProviderHealth(
                provider=name,
                configured=configured[name],
                last_run=RunOut(
                    job=last.job,
                    status=last.status,
                    started_at=last.started_at,
                    finished_at=last.finished_at,
                    records_seen=last.records_seen,
                    records_inserted=last.records_inserted,
                    records_rejected=last.records_rejected,
                    error=last.error,
                )
                if last
                else None,
                last_success_at=last_ok,
                failed_runs_24h=int(failed or 0),
            )
        )

    total = session.scalar(select(func.count()).select_from(Instrument)) or 0
    tracked_rows = session.execute(
        select(Instrument.id, func.max(MarketBar.bar_date))
        .outerjoin(
            MarketBar,
            (MarketBar.instrument_id == Instrument.id) & (MarketBar.quality_status != "INVALID"),
        )
        .where(Instrument.is_tracked.is_(True))
        .group_by(Instrument.id)
    ).all()
    with_bars = sum(1 for _, d in tracked_rows if d is not None)
    stale = sum(
        1
        for _, d in tracked_rows
        if d is None or (today - d).days > settings.eod_max_staleness_days
    )

    since = now - timedelta(days=7)
    issues_counts = {
        row[0]: row[1]
        for row in session.execute(
            select(DataQualityIssue.severity, func.count())
            .where(DataQualityIssue.detected_at >= since)
            .group_by(DataQualityIssue.severity)
        )
    }
    recent = session.execute(
        select(DataQualityIssue, Instrument.ticker)
        .outerjoin(Instrument, Instrument.id == DataQualityIssue.instrument_id)
        .order_by(DataQualityIssue.detected_at.desc())
        .limit(10)
    ).all()
    dead = session.scalar(select(func.count()).select_from(IngestionDeadLetter)) or 0
    source: Literal["PROVIDER", "DEMO"] = (
        "PROVIDER" if settings.data_source_mode.value == "PROVIDER" else "DEMO"
    )
    return DataHealthResponse(
        as_of=now,
        data_source_mode=source,
        providers=providers,
        coverage=Coverage(
            instruments_total=int(total),
            instruments_tracked=len(tracked_rows),
            with_bars=with_bars,
            stale=stale,
        ),
        issues_last_7d={
            "ERROR": issues_counts.get("ERROR", 0),
            "WARNING": issues_counts.get("WARNING", 0),
            "INFO": issues_counts.get("INFO", 0),
        },
        recent_issues=[
            QualityIssueOut(
                provider=i.provider,
                rule_code=i.rule_code,
                severity=i.severity,
                ticker=ticker,
                bar_date=i.bar_date,
                message=i.message,
                detected_at=i.detected_at,
            )
            for i, ticker in recent
        ],
        dead_letters=int(dead),
    )
