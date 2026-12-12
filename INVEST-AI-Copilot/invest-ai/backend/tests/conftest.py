from __future__ import annotations

import os
from collections.abc import Iterator

import pytest

# Ambiente determinístico: nunca lê .env nem usa segredos reais.
_SAFE_ENV = {
    "APP_ENV": "test",
    "TRADING_MODE": "PAPER",
    "LIVE_TRADING_ENABLED": "false",
    "BRAPI_TOKEN": "",
    "POSTGRES_PASSWORD": "test-password-not-secret",
    "DATABASE_URL": "",
    "REDIS_URL": "redis://localhost:6379/15",
}


@pytest.fixture(autouse=True)
def _safe_env(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    from app.core import config

    # Testes de integração usam o ambiente real (CI/Compose); os demais são herméticos.
    if "integration" not in request.keywords:
        for key in list(os.environ):
            if key.startswith(("BRAPI_", "OLLAMA_", "CVM_", "POSTGRES_", "MARKET_", "EOD_")):
                monkeypatch.delenv(key, raising=False)
        for key, value in _SAFE_ENV.items():
            monkeypatch.setenv(key, value)
    config.get_settings.cache_clear()
    yield
    config.get_settings.cache_clear()


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    gates = {"integration": "INTEGRATION_TESTS", "live": "LIVE_PROVIDER_TESTS"}
    for item in items:
        for marker, env in gates.items():
            if marker in item.keywords and os.environ.get(env) != "1":
                item.add_marker(pytest.mark.skip(reason=f"opt-in: defina {env}=1"))
