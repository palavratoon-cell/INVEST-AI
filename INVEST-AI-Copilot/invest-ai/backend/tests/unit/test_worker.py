from __future__ import annotations

from typing import Any

from app.core.heartbeat import HEARTBEAT_KEY, read_heartbeat, write_heartbeat
from app.workers.celery_app import celery_app
from app.workers.tasks import heartbeat


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def set(self, key: str, value: str, ex: int | None = None) -> None:
        self.store[key] = value

    def get(self, key: str) -> str | None:
        return self.store.get(key)


def test_heartbeat_roundtrip() -> None:
    fake: Any = FakeRedis()
    written = write_heartbeat(fake)
    assert HEARTBEAT_KEY in fake.store
    assert read_heartbeat(fake) == written


def test_read_heartbeat_none_when_missing() -> None:
    fake: Any = FakeRedis()
    assert read_heartbeat(fake) is None


def test_task_registered_and_scheduled(monkeypatch: Any) -> None:
    fake: Any = FakeRedis()
    monkeypatch.setattr("app.core.heartbeat.get_redis", lambda: fake)
    assert "system.heartbeat" in celery_app.tasks
    assert celery_app.conf.beat_schedule["system-heartbeat"]["task"] == "system.heartbeat"
    assert heartbeat.run()  # execução direta, sem broker
    assert HEARTBEAT_KEY in fake.store
