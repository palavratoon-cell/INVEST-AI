"""Contratos comuns dos adapters (spec 3.1): envelope, erros, retry, circuit breaker, cache."""

from __future__ import annotations

import hashlib
import logging
import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Protocol
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from pydantic import BaseModel
from tenacity import (
    RetryCallState,
    Retrying,
    retry_if_exception_type,
    stop_after_attempt,
)

logger = logging.getLogger(__name__)

_SENSITIVE_QUERY_KEYS = {"token", "apikey", "api_key", "key", "access_token"}


class Envelope(BaseModel):
    """Metadados obrigatórios de proveniência/tempo de todo dado externo (spec 3.1)."""

    provider: str
    instrument_id: str | None = None
    event_time: datetime
    published_at: datetime | None = None
    available_at: datetime
    ingested_at: datetime
    source_url: str
    revision: int = 1
    raw_hash: str
    delay_seconds: int | None = None
    quality_status: str
    license_scope: str


class ProviderError(Exception):
    """Falha ao consultar um provedor externo."""


class RetriableError(ProviderError):
    """Erro transitório (429/5xx/timeout/rede)."""

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class RateLimitedError(RetriableError):
    pass


class ProviderAuthError(ProviderError):
    """401/403: credencial ausente, inválida ou plano sem o recurso. Não é retentado."""


class NoDataError(ProviderError):
    """404 documentado: nenhum dado para o pedido."""


class ContractError(ProviderError):
    """Resposta fora do schema esperado — nunca é 'consertada' silenciosamente."""


class CircuitOpenError(ProviderError):
    pass


@dataclass(frozen=True)
class RawResponse:
    """Corpo original recebido, com hash SHA-256 calculado sobre os bytes exatos."""

    provider: str
    kind: str
    url: str
    body: bytes
    sha256: str
    fetched_at: datetime
    status_code: int
    content_type: str | None
    request_meta: dict[str, object] = field(default_factory=dict)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sanitize_url(url: str) -> str:
    """Remove query params sensíveis antes de persistir/logar a URL de origem."""
    parts = urlsplit(url)
    query = [
        (k, "***" if k.lower() in _SENSITIVE_QUERY_KEYS else v) for k, v in parse_qsl(parts.query)
    ]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


class MarketDataProvider(Protocol):
    name: str

    def fetch_instruments(self) -> object: ...
    def fetch_bars(self, ticker: str, start: object, end: object) -> object: ...
    def fetch_quote(self, tickers: list[str]) -> object: ...


class ResponseCache(Protocol):
    def get(self, key: str) -> bytes | None: ...
    def set(self, key: str, value: bytes, ttl_seconds: int) -> None: ...


class CircuitBreaker:
    """Abre após `failure_threshold` falhas consecutivas; meia-abertura após `reset_seconds`."""

    def __init__(
        self,
        failure_threshold: int = 5,
        reset_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._threshold = failure_threshold
        self._reset = reset_seconds
        self._clock = clock
        self._failures = 0
        self._opened_at: float | None = None

    def before_call(self) -> None:
        if self._opened_at is None:
            return
        if self._clock() - self._opened_at >= self._reset:
            return  # meia-abertura: permite uma tentativa de sondagem
        raise CircuitOpenError("circuit breaker aberto: provedor em falhas consecutivas")

    def record_success(self) -> None:
        self._failures = 0
        self._opened_at = None

    def record_failure(self) -> None:
        self._failures += 1
        if self._failures >= self._threshold:
            self._opened_at = self._clock()


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return max(0.0, float(value))
    except ValueError:
        return None  # formato HTTP-date não é usado pelos provedores atuais


class HttpFetcher:
    """GET com timeout, retry com jitter (429/5xx/rede), Retry-After e circuit breaker."""

    def __init__(
        self,
        client: httpx.Client,
        provider: str,
        *,
        max_attempts: int = 4,
        base_wait: float = 1.0,
        max_wait: float = 30.0,
        breaker: CircuitBreaker | None = None,
        cache: ResponseCache | None = None,
        sleep: Callable[[float], None] = time.sleep,
        rng: random.Random | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client
        self._provider = provider
        self._max_attempts = max_attempts
        self._base_wait = base_wait
        self._max_wait = max_wait
        self._breaker = breaker or CircuitBreaker()
        self._cache = cache
        self._sleep = sleep
        self._rng = rng or random.Random()  # noqa: S311 - jitter, não criptografia
        self._clock = clock

    def _wait(self, state: RetryCallState) -> float:
        exc = state.outcome.exception() if state.outcome else None
        attempt = state.attempt_number
        backoff = min(self._max_wait, self._base_wait * (2 ** (attempt - 1)))
        jitter = self._rng.uniform(0, backoff / 2)
        retry_after = exc.retry_after if isinstance(exc, RetriableError) else None
        if retry_after is not None:
            return float(min(self._max_wait, max(retry_after, backoff)) + jitter)
        return float(backoff + jitter)

    def get(
        self,
        url: str,
        *,
        kind: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        cache_ttl: int = 0,
    ) -> RawResponse:
        cache_key = _cache_key(url, params)
        if self._cache is not None and cache_ttl > 0:
            hit = self._cache.get(cache_key)
            if hit is not None:
                return self._build(kind, url, params, hit, 200, "application/json", cached=True)

        retrying = Retrying(
            retry=retry_if_exception_type(RetriableError),
            stop=stop_after_attempt(self._max_attempts),
            wait=self._wait,
            sleep=self._sleep,
            reraise=True,
        )
        raw: RawResponse = retrying(self._attempt, url, kind, params, headers)
        if self._cache is not None and cache_ttl > 0:
            self._cache.set(cache_key, raw.body, cache_ttl)
        return raw

    def _attempt(
        self, url: str, kind: str, params: dict[str, str] | None, headers: dict[str, str] | None
    ) -> RawResponse:
        self._breaker.before_call()
        try:
            response = self._client.get(url, params=params, headers=headers)
        except (httpx.TimeoutException, httpx.TransportError) as exc:
            self._breaker.record_failure()
            raise RetriableError(f"{self._provider}: falha de rede ({type(exc).__name__})") from exc

        status = response.status_code
        if status == 429:
            self._breaker.record_failure()
            raise RateLimitedError(
                f"{self._provider}: limite de requisições excedido",
                _parse_retry_after(response.headers.get("Retry-After")),
            )
        if status >= 500:
            self._breaker.record_failure()
            raise RetriableError(
                f"{self._provider}: erro {status} do servidor",
                _parse_retry_after(response.headers.get("Retry-After")),
            )
        self._breaker.record_success()
        if status in (401, 403):
            raise ProviderAuthError(f"{self._provider}: acesso negado ({status})")
        if status == 404:
            raise NoDataError(f"{self._provider}: nenhum dado encontrado (404)")
        if status >= 400:
            raise ProviderError(f"{self._provider}: requisição rejeitada ({status})")
        return self._build(
            kind, url, params, response.content, status, response.headers.get("content-type")
        )

    def _build(
        self,
        kind: str,
        url: str,
        params: dict[str, str] | None,
        body: bytes,
        status: int,
        content_type: str | None,
        cached: bool = False,
    ) -> RawResponse:
        full_url = sanitize_url(url + ("?" + urlencode(params) if params else ""))
        return RawResponse(
            provider=self._provider,
            kind=kind,
            url=full_url,
            body=body,
            sha256=sha256_hex(body),
            fetched_at=self._clock(),
            status_code=status,
            content_type=content_type,
            request_meta={"from_cache": cached},
        )


def _cache_key(url: str, params: dict[str, str] | None) -> str:
    canon = url + "?" + urlencode(sorted((params or {}).items()))
    return "invest-ai:http:" + sha256_hex(canon.encode())
