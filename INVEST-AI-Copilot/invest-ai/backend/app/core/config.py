"""Configuração tipada com validação fail-fast (spec 18 e 19)."""

from __future__ import annotations

from enum import StrEnum
from functools import lru_cache
from typing import Self
from urllib.parse import quote

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class TradingMode(StrEnum):
    PAPER = "PAPER"
    DEMO = "DEMO"
    REAL = "REAL"


class MarketDataMode(StrEnum):
    EOD = "EOD"
    DEMO = "DEMO"


class DataSourceMode(StrEnum):
    """Origem efetiva dos dados de mercado exibidos ao usuário."""

    PROVIDER = "PROVIDER"
    DEMO = "DEMO"


class ConfigurationError(ValueError):
    """Configuração insegura ou inválida; a aplicação não deve iniciar."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    app_env: str = "development"
    log_level: str = "INFO"

    trading_mode: TradingMode = TradingMode.PAPER
    live_trading_enabled: bool = False
    market_timezone: str = "America/Sao_Paulo"
    market_data_mode: MarketDataMode = MarketDataMode.EOD

    brapi_base_url: str = "https://brapi.dev"
    brapi_token: SecretStr | None = None
    eod_max_staleness_days: int = Field(default=4, ge=1, le=30)
    cvm_base_url: str = "https://dados.cvm.gov.br"
    http_timeout_seconds: float = Field(default=30.0, gt=0, le=300)
    brapi_include_raw: bool = False
    brapi_max_symbols_per_call: int = Field(default=1, ge=1, le=50)
    divergence_tolerance_pct: float = Field(default=0.5, gt=0, le=50)
    eod_availability_lag_hours: int = Field(default=12, ge=0, le=72)
    raw_storage_dir: str = "data/raw"

    postgres_host: str = "postgres"
    postgres_port: int = 5432
    postgres_db: str = "invest_ai"
    postgres_user: str = "invest_ai"
    postgres_password: SecretStr | None = None
    database_url: SecretStr | None = None

    redis_url: str = "redis://redis:6379/0"

    ollama_base_url: str = "http://ollama:11434"
    ollama_chat_model: str = "qwen3:8b"
    ollama_embed_model: str = "qwen3-embedding:0.6b"

    risk_per_trade_pct: float = 0.5
    max_issuer_exposure_pct: float = 10
    max_sector_exposure_pct: float = 25
    max_daily_loss_pct: float = 2
    max_drawdown_pct: float = 8

    @model_validator(mode="after")
    def _enforce_safety(self) -> Self:
        if self.trading_mode is TradingMode.REAL:
            raise ConfigurationError(
                "TRADING_MODE=REAL não é suportado: apenas PAPER ou DEMO nesta versão."
            )
        if self.live_trading_enabled:
            raise ConfigurationError(
                "LIVE_TRADING_ENABLED=true é proibido: nenhuma integração de dinheiro real "
                "está habilitada."
            )
        return self

    @property
    def brapi_token_value(self) -> str | None:
        if self.brapi_token is None:
            return None
        value = self.brapi_token.get_secret_value().strip()
        return value or None

    @property
    def data_source_mode(self) -> DataSourceMode:
        """PROVIDER só com credencial e modo EOD; caso contrário, DEMO explícito."""
        if self.market_data_mode is MarketDataMode.EOD and self.brapi_token_value:
            return DataSourceMode.PROVIDER
        return DataSourceMode.DEMO

    @property
    def sqlalchemy_url(self) -> str:
        if self.database_url is not None and self.database_url.get_secret_value().strip():
            url = self.database_url.get_secret_value().strip()
        else:
            if self.postgres_password is None or not self.postgres_password.get_secret_value():
                raise ConfigurationError(
                    "Defina DATABASE_URL ou POSTGRES_PASSWORD (use `make init` para gerar o .env)."
                )
            password = quote(self.postgres_password.get_secret_value(), safe="")
            url = (
                f"postgresql://{quote(self.postgres_user, safe='')}:{password}"
                f"@{self.postgres_host}:{self.postgres_port}/{self.postgres_db}"
            )
        # Força o driver psycopg 3.
        for prefix in ("postgresql://", "postgres://"):
            if url.startswith(prefix):
                return "postgresql+psycopg://" + url[len(prefix) :]
        return url

    def secret_values(self) -> list[str]:
        """Valores sensíveis usados pelo filtro de redaction de logs."""
        values: list[str] = []
        for secret in (self.brapi_token, self.postgres_password, self.database_url):
            if secret is not None and secret.get_secret_value():
                values.append(secret.get_secret_value())
        return values


@lru_cache
def get_settings() -> Settings:
    return Settings()
