from __future__ import annotations

from pathlib import Path

from app.core.config import Settings

ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"
# Variáveis lidas apenas pelo Docker Compose, não pelo backend.
COMPOSE_ONLY = {"HTTP_PORT"}


def test_env_example_matches_settings_and_has_no_secrets() -> None:
    keys: dict[str, str] = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name, _, value = line.partition("=")
            keys[name] = value
    fields = {name.upper() for name in Settings.model_fields}
    unknown = set(keys) - fields - COMPOSE_ONLY
    assert not unknown, f"variáveis do .env.example sem campo em Settings: {sorted(unknown)}"
    # Segredos nunca vêm preenchidos no arquivo de exemplo.
    for secret in ("BRAPI_TOKEN", "POSTGRES_PASSWORD", "DATABASE_URL"):
        assert keys[secret] == ""
    assert keys["LIVE_TRADING_ENABLED"] == "false" and keys["TRADING_MODE"] == "PAPER"


def test_example_settings_are_loadable_and_safe(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            name, _, value = line.partition("=")
            monkeypatch.setenv(name, value)
    monkeypatch.setenv("POSTGRES_PASSWORD", "x-test")
    settings = Settings()
    assert settings.live_trading_enabled is False
    assert settings.data_source_mode.value == "DEMO"
