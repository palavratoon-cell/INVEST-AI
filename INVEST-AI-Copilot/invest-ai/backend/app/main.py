from __future__ import annotations

from fastapi import FastAPI

from app.api import data_health, health, instruments, market, system
from app.core.config import get_settings
from app.core.errors import CorrelationMiddleware, install_error_handlers
from app.core.logging import configure_logging


def create_app() -> FastAPI:
    settings = get_settings()  # fail-fast: configuração insegura impede a inicialização
    configure_logging(settings.log_level, settings.secret_values())
    app = FastAPI(
        title="INVEST AI",
        version=system.APP_VERSION,
        description="Plataforma de inteligência financeira — modo PAPER/DEMO. Sem ordens reais.",
        docs_url="/api/docs" if settings.app_env != "production" else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if settings.app_env != "production" else None,
    )
    app.add_middleware(CorrelationMiddleware)
    install_error_handlers(app)
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(system.router, prefix="/api/v1")
    app.include_router(instruments.router, prefix="/api/v1")
    app.include_router(market.router, prefix="/api/v1")
    app.include_router(data_health.router, prefix="/api/v1")
    return app


app = create_app()
