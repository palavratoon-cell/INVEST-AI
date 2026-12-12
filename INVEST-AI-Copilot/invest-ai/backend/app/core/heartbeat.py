"""Heartbeats do scheduler/worker armazenados no Redis (spec 18: healthchecks)."""

from __future__ import annotations

from datetime import datetime

import redis

from app.core.config import get_settings
from app.core.time import utc_now

HEARTBEAT_KEY = "invest-ai:heartbeat:worker"
HEARTBEAT_TTL_SECONDS = 600


def get_redis() -> redis.Redis:
    return redis.Redis.from_url(
        get_settings().redis_url, socket_connect_timeout=2, socket_timeout=2, decode_responses=True
    )


def write_heartbeat(client: redis.Redis | None = None) -> datetime:
    client = client or get_redis()
    now = utc_now()
    client.set(HEARTBEAT_KEY, now.isoformat(), ex=HEARTBEAT_TTL_SECONDS)
    return now


def read_heartbeat(client: redis.Redis | None = None) -> datetime | None:
    client = client or get_redis()
    raw = client.get(HEARTBEAT_KEY)
    return datetime.fromisoformat(str(raw)) if raw else None
