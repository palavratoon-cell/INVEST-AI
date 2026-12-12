from __future__ import annotations

import random

import httpx
import pytest

from app.providers.base import (
    CircuitBreaker,
    CircuitOpenError,
    HttpFetcher,
    NoDataError,
    ProviderAuthError,
    ProviderError,
    RateLimitedError,
    RetriableError,
    sanitize_url,
)


class DictCache:
    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}
        self.sets = 0

    def get(self, key: str) -> bytes | None:
        return self.store.get(key)

    def set(self, key: str, value: bytes, ttl_seconds: int) -> None:
        self.store[key] = value
        self.sets += 1


def make(
    handler: httpx.MockTransport | None = None,
    responses: list[httpx.Response | Exception] | None = None,
    **kw: object,
) -> tuple[HttpFetcher, list[float], list[httpx.Request]]:
    sleeps: list[float] = []
    calls: list[httpx.Request] = []
    queue = list(responses or [])

    def respond(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        item = queue.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    client = httpx.Client(transport=handler or httpx.MockTransport(respond))
    fetcher = HttpFetcher(
        client,
        "TEST",
        sleep=sleeps.append,
        rng=random.Random(1),  # noqa: S311
        base_wait=1.0,
        max_wait=10.0,
        **kw,  # type: ignore[arg-type]
    )
    return fetcher, sleeps, calls


def test_success_returns_exact_body_hash_and_sanitized_url() -> None:
    f, _, calls = make(responses=[httpx.Response(200, content=b'{"a":1}')])
    raw = f.get("https://x.test/api", kind="k", params={"symbols": "DEMO3"})
    assert raw.body == b'{"a":1}'
    assert len(raw.sha256) == 64
    assert raw.url == "https://x.test/api?symbols=DEMO3"
    assert len(calls) == 1


def test_retries_5xx_then_succeeds_with_backoff() -> None:
    f, sleeps, calls = make(
        responses=[httpx.Response(503), httpx.Response(502), httpx.Response(200, content=b"ok")]
    )
    assert f.get("https://x.test", kind="k").body == b"ok"
    assert len(calls) == 3
    assert len(sleeps) == 2
    assert sleeps[1] > sleeps[0] * 0.9  # backoff crescente (com jitter)


def test_429_honors_retry_after() -> None:
    f, sleeps, _ = make(
        responses=[
            httpx.Response(429, headers={"Retry-After": "7"}),
            httpx.Response(200, content=b"ok"),
        ]
    )
    f.get("https://x.test", kind="k")
    assert sleeps[0] >= 7


def test_gives_up_after_max_attempts() -> None:
    f, sleeps, calls = make(responses=[httpx.Response(500)] * 4, max_attempts=4)
    with pytest.raises(RetriableError):
        f.get("https://x.test", kind="k")
    assert len(calls) == 4 and len(sleeps) == 3


def test_persistent_429_raises_rate_limited() -> None:
    f, _, _ = make(responses=[httpx.Response(429)] * 2, max_attempts=2)
    with pytest.raises(RateLimitedError):
        f.get("https://x.test", kind="k")


def test_network_error_is_retried() -> None:
    f, _, calls = make(responses=[httpx.ConnectTimeout("t"), httpx.Response(200, content=b"ok")])
    assert f.get("https://x.test", kind="k").body == b"ok"
    assert len(calls) == 2


@pytest.mark.parametrize("status", [401, 403])
def test_auth_errors_are_not_retried(status: int) -> None:
    f, sleeps, calls = make(responses=[httpx.Response(status)])
    with pytest.raises(ProviderAuthError):
        f.get("https://x.test", kind="k")
    assert len(calls) == 1 and sleeps == []


def test_404_is_no_data_and_other_4xx_is_provider_error() -> None:
    f, _, _ = make(responses=[httpx.Response(404), httpx.Response(400)])
    with pytest.raises(NoDataError):
        f.get("https://x.test", kind="k")
    with pytest.raises(ProviderError) as exc:
        f.get("https://x.test", kind="k")
    assert not isinstance(exc.value, RetriableError)


def test_circuit_breaker_opens_and_half_opens() -> None:
    now = [0.0]
    breaker = CircuitBreaker(failure_threshold=2, reset_seconds=30, clock=lambda: now[0])
    f, _, calls = make(
        responses=[httpx.Response(500), httpx.Response(500), httpx.Response(200, content=b"ok")],
        breaker=breaker,
        max_attempts=1,
    )
    for _ in range(2):
        with pytest.raises(RetriableError):
            f.get("https://x.test", kind="k")
    with pytest.raises(CircuitOpenError):
        f.get("https://x.test", kind="k")
    assert len(calls) == 2  # circuito aberto não chega à rede
    now[0] = 31
    assert f.get("https://x.test", kind="k").body == b"ok"


def test_cache_hit_avoids_network_and_keeps_same_hash() -> None:
    cache = DictCache()
    f, _, calls = make(responses=[httpx.Response(200, content=b'{"v":1}')], cache=cache)
    first = f.get("https://x.test", kind="k", params={"a": "1"}, cache_ttl=60)
    second = f.get("https://x.test", kind="k", params={"a": "1"}, cache_ttl=60)
    assert len(calls) == 1
    assert first.sha256 == second.sha256
    assert second.request_meta["from_cache"] is True


def test_no_cache_when_ttl_zero() -> None:
    cache = DictCache()
    f, _, _ = make(responses=[httpx.Response(200, content=b"x")], cache=cache)
    f.get("https://x.test", kind="k")
    assert cache.sets == 0


def test_sanitize_url_masks_secrets() -> None:
    assert "abc123" not in sanitize_url("https://x.test/p?token=abc123&symbols=A")
    assert "symbols=A" in sanitize_url("https://x.test/p?token=abc123&symbols=A")
