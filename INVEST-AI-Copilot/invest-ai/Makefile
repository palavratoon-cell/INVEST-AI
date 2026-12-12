SHELL := /bin/sh
COMPOSE ?= docker compose

.DEFAULT_GOAL := help
.PHONY: help init models up migrate seed-demo backfill test lint typecheck down logs ps config

help: ## Lista os alvos
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

init: ## Cria .env (senha aleatória), constrói imagens e provisiona modelos Ollama
	@sh scripts/init-env.sh
	$(COMPOSE) build
	$(MAKE) models

models: ## Baixa os modelos Ollama configurados (idempotente)
	$(COMPOSE) --profile init up -d ollama
	$(COMPOSE) --profile init run --rm ollama-init

up: ## Sobe a stack (migrações rodam como job único antes da API)
	$(COMPOSE) up -d --build

migrate: ## Aplica migrações Alembic
	$(COMPOSE) run --rm migrate

seed-demo: ## Carrega fixtures DEMO explicitamente sinalizadas (Fase 1)
	$(COMPOSE) run --rm backend python -m app.cli seed-demo

backfill: ## Importa histórico EOD do provedor (exige BRAPI_TOKEN) (Fase 1)
	$(COMPOSE) run --rm backend python -m app.cli backfill

test: ## Testes do backend em contêiner
	$(COMPOSE) --profile test run --rm --build backend-test

lint: ## Ruff no contêiner de teste
	$(COMPOSE) --profile test run --rm --build backend-test ruff check .

typecheck: ## mypy no contêiner de teste
	$(COMPOSE) --profile test run --rm --build backend-test mypy app

config: ## Valida o docker-compose.yml
	$(COMPOSE) config --quiet

down: ## Para a stack (volumes preservados)
	$(COMPOSE) down

logs: ## Segue os logs
	$(COMPOSE) logs -f --tail=100

ps: ## Estado dos serviços
	$(COMPOSE) ps
