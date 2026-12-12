"""Cache de respostas HTTP de provedores em Redis. Falhas de cache nunca derrubam a ingestão."""

from __future__ import annotations

import logging

import redis

logger = logging.getLogger(__name__)


class RedisResponseCache:
    def __init__(self, client: redis.Redis) -> None:
        self._client = client

    def get(self, key: str) -> bytes | None:
        try:
            value = self._client.get(key)
        except redis.RedisError:
            logger.warning("cache indisponível (get); seguindo sem cache")
            return None
        return value if isinstance(value, bytes) else None

    def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        try:
            self._client.set(key, value, ex=ttl_seconds)
        except redis.RedisError:
            logger.warning("cache indisponível (set); seguindo sem cache")
