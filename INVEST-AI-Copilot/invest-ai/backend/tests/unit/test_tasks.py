from __future__ import annotations

from typing import Any

from app.workers import tasks


def test_brapi_daily_is_skipped_without_token_and_never_touches_network_or_db() -> None:
    result: dict[str, Any] = tasks.brapi_eod_daily.run()
    assert result["status"] == "SKIPPED"
    assert "BRAPI_TOKEN" in result["reason"]


def test_beat_schedule_covers_ingestion_jobs() -> None:
    from app.workers.celery_app import celery_app

    schedule = celery_app.conf.beat_schedule
    assert schedule["brapi-eod-daily"]["task"] == "ingest.brapi_eod_daily"
    assert schedule["cvm-daily"]["task"] == "ingest.cvm_daily"
    assert {"ingest.brapi_eod_daily", "ingest.cvm_daily"} <= set(celery_app.tasks)
