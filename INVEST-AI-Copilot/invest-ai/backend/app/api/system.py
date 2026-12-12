"""Estado do sistema para o banner PAPER/DEMO e salvaguardas (spec 14 e 19)."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app.core.config import DataSourceMode, TradingMode, get_settings
from app.core.time import utc_now

router = APIRouter(prefix="/system", tags=["system"])

APP_VERSION = "0.2.0"


class Banner(BaseModel):
    level: Literal["PAPER", "DEMO"]
    text: str


class SystemStatus(BaseModel):
    app_version: str
    trading_mode: Literal["PAPER", "DEMO"]
    live_trading_enabled: Literal[False]
    data_source_mode: Literal["PROVIDER", "DEMO"]
    market_data_mode: str
    market_timezone: str
    server_time_utc: str
    banner: Banner
    safeguards: dict[str, bool]


def build_banner(trading: TradingMode, source: DataSourceMode) -> Banner:
    data_text = (
        "Dados de fornecedor via BRAPI (EOD, atrasados)."
        if source is DataSourceMode.PROVIDER
        else "Dados DEMO: fixtures sintéticas, não são cotações reais."
    )
    level: Literal["PAPER", "DEMO"] = (
        "DEMO" if trading is TradingMode.DEMO or source is DataSourceMode.DEMO else "PAPER"
    )
    return Banner(
        level=level,
        text=f"MODO {trading.value} — simulação, nenhuma ordem real é enviada. {data_text}",
    )


@router.get("/status", response_model=SystemStatus)
def system_status() -> SystemStatus:
    settings = get_settings()
    source = settings.data_source_mode
    trading = settings.trading_mode
    return SystemStatus(
        app_version=APP_VERSION,
        trading_mode=trading.value,
        live_trading_enabled=False,
        data_source_mode=source.value,
        market_data_mode=settings.market_data_mode.value,
        market_timezone=settings.market_timezone,
        server_time_utc=utc_now().isoformat(),
        banner=build_banner(trading, source),
        safeguards={
            "llm_can_place_orders": False,
            "broker_integration_enabled": False,
            "real_money_enabled": False,
        },
    )
