from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import ConfigurationError, DataSourceMode, Settings, TradingMode


def make(**kwargs: object) -> Settings:
    return Settings(**kwargs)  # type: ignore[arg-type]


def test_defaults_are_paper_and_live_disabled() -> None:
    s = make()
    assert s.trading_mode is TradingMode.PAPER
    assert s.live_trading_enabled is False


def test_real_mode_is_rejected() -> None:
    with pytest.raises((ConfigurationError, ValidationError)):
        make(trading_mode="REAL")


def test_live_trading_flag_is_rejected() -> None:
    with pytest.raises((ConfigurationError, ValidationError)):
        make(live_trading_enabled=True)


def test_without_token_data_source_is_demo() -> None:
    assert make().data_source_mode is DataSourceMode.DEMO
    assert make(brapi_token="   ").data_source_mode is DataSourceMode.DEMO


def test_with_token_data_source_is_provider() -> None:
    assert make(brapi_token="abc123").data_source_mode is DataSourceMode.PROVIDER


def test_demo_market_data_mode_forces_demo_even_with_token() -> None:
    s = make(brapi_token="abc123", market_data_mode="DEMO")
    assert s.data_source_mode is DataSourceMode.DEMO


def test_database_url_composed_from_parts_and_password_is_quoted() -> None:
    s = make(postgres_password="p@ss/w:rd", postgres_host="db")
    assert s.sqlalchemy_url == "postgresql+psycopg://invest_ai:p%40ss%2Fw%3Ard@db:5432/invest_ai"


def test_database_url_requires_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("POSTGRES_PASSWORD")
    with pytest.raises(ConfigurationError):
        make().sqlalchemy_url  # noqa: B018


def test_explicit_database_url_is_normalised_to_psycopg3() -> None:
    s = make(database_url="postgres://u:p@h:5432/d")
    assert s.sqlalchemy_url == "postgresql+psycopg://u:p@h:5432/d"


def test_secret_values_are_collected_but_not_in_repr() -> None:
    s = make(brapi_token="tok-very-secret", postgres_password="pw-very-secret")
    assert "tok-very-secret" in s.secret_values()
    assert "tok-very-secret" not in repr(s)
    assert "pw-very-secret" not in repr(s)
