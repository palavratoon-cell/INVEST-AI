# INVEST AI

Plataforma de inteligência financeira para o pequeno investidor (ações à vista da B3). **Modo PAPER/DEMO**:
nenhuma ordem real, nenhuma integração com corretora, `LIVE_TRADING_ENABLED=false` obrigatório. Sinais futuros são
**hipóteses testáveis** — não há promessa de rentabilidade.

Referência normativa: [docs/ESPECIFICACAO-TECNICA.md](docs/ESPECIFICACAO-TECNICA.md) · regras do projeto:
[.github/copilot-instructions.md](.github/copilot-instructions.md) · plano e ADRs: [docs/PLANO-FASES.md](docs/PLANO-FASES.md).

## Estado atual

| Fase | Situação |
|---|---|
| 0 — Fundação | Implementada. Código, migrações, testes e build verificados; a stack Docker **não foi executada** neste ambiente (ver [Pendências](#pendências-e-limites-conhecidos)). |
| 1 — Dados (BRAPI EOD, CVM, COTAHIST por arquivo) | Implementada e testada (inclui contratos contra CVM e BRAPI reais). Dados de mercado reais exigem `BRAPI_TOKEN`; sem ele, **DEMO sinalizado**. |
| 2–8 | Não iniciadas (aguardam validação humana das fases 0–1). |

## Pré-requisitos (não instalados por este repositório)

- **Docker Engine + plugin Compose v2** (Linux), **Docker Desktop com WSL2** (Windows) — instale por conta própria.
- RAM: 16 GB mínimo (32 GB recomendado com o modelo `qwen3:8b`). **CPU basta**; GPU é opcional.
- Para desenvolver sem Docker: Python 3.12, Node `^22.22.3 || ^24.15 || >=26`, PostgreSQL 17 com pgvector e Redis.

## Início rápido

### Linux / WSL2 (use o terminal dentro do WSL2, com o repositório no sistema de arquivos do WSL)

```bash
make init      # cria .env (senha aleatória), constrói imagens e baixa modelos Ollama (idempotente)
make up        # sobe a stack; migrações rodam como job único antes da API
make seed-demo # fixtures DEMO sintéticas (sinalizadas) — para ver a interface sem token
```

### Windows (PowerShell, Docker Desktop)

```powershell
./scripts/dev.ps1 init
./scripts/dev.ps1 up
./scripts/dev.ps1 seed-demo
```

Abra <http://127.0.0.1:8080>. Somente o proxy Nginx publica porta (em loopback). PostgreSQL, Redis e Ollama ficam
na rede interna do Compose.

### GPU (opcional)

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d   # NVIDIA Container Toolkit
```

### Dados reais (Fase 1)

1. Crie uma conta na BRAPI e coloque o token em `.env` (`BRAPI_TOKEN=...`). Nunca versione o `.env`.
2. `make up` novamente (recarrega o ambiente) e então:

```bash
docker compose run --rm backend python -m app.cli sync-cvm            # emissores + tickers (FCA) da CVM
docker compose run --rm backend python -m app.cli sync-brapi-instruments
docker compose run --rm backend python -m app.cli track PETR4,VALE3   # instrumentos acompanhados pelo agendador
make backfill                                                         # histórico EOD dos rastreados (BRAPI)
docker compose run --rm backend python -m app.cli sync-filings --year 2025 --category DFP
```

O Celery Beat executa diariamente a ingestão EOD (22:30 UTC, seg–sex) e a CVM (09:00 UTC). Sem `BRAPI_TOKEN` as
execuções BRAPI ficam registradas como `SKIPPED` — nada é inventado.

**COTAHIST (B3):** o hub público da B3 veda coleta automatizada. Baixe o arquivo manualmente pelo canal permitido e importe:
`docker compose run --rm -v "$PWD:/in:ro" backend python -m app.cli import-cotahist /in/COTAHIST_A2025.ZIP`.

## Comandos

| Comando | Efeito |
|---|---|
| `make init` / `make models` | `.env`, build, modelos Ollama (só baixa o que falta) |
| `make up` / `make down` | sobe / para a stack (volumes preservados) |
| `make migrate` | `alembic upgrade head` |
| `make seed-demo` | fixtures DEMO sintéticas |
| `make backfill` | histórico EOD via BRAPI (exige token) |
| `make test` / `make lint` / `make typecheck` | testes, Ruff e mypy no contêiner de teste |
| `make config` | valida o `docker-compose.yml` |

`make backup` e `make restore-test` (spec 18) **não existem ainda**: pertencem à Fase 7.

## Desenvolvimento local (sem Docker)

```powershell
cd backend
python -m venv .venv ; .\.venv\Scripts\python -m pip install -e ".[dev]"
.\.venv\Scripts\ruff check . ; .\.venv\Scripts\mypy app ; .\.venv\Scripts\python -m pytest         # unit + contratos
# Integração (PostgreSQL com pgvector + Redis reais; aplique `alembic upgrade head` antes):
$env:INTEGRATION_TESTS="1"; $env:DATABASE_URL="postgresql://..." ; .\.venv\Scripts\python -m pytest
# Contratos contra provedores reais (somente leitura; BRAPI usa tickers gratuitos documentados):
$env:LIVE_PROVIDER_TESTS="1"; .\.venv\Scripts\python -m pytest tests/contracts
cd ..\frontend ; npm ci ; npm run lint ; npm test ; npm run build
```

Para a interface em desenvolvimento use `npm start` (proxy `/api` → `127.0.0.1:8000`, `frontend/proxy.conf.json`).

## Arquitetura (resumo)

Monólito modular Python ([ADR 0001](docs/adr/0001-monolito-modular.md)): API FastAPI, worker Celery, Celery Beat,
job de migração; Angular + Nginx; PostgreSQL/pgvector; Redis; Ollama isolado. Dados: raw imutável (SHA-256) →
validação de qualidade → canonical versionado com `available_at` point-in-time
([ADR 0002](docs/adr/0002-fontes-e-semantica-temporal.md), [contratos de dados](docs/data-contracts/)).

API principal (`/api/v1`): `health/live`, `health/ready`, `system/status`, `instruments`, `market/{id}/bars`,
`market/{id}/quote`, `data-health`. Documentação OpenAPI em `/api/docs` (desabilitada com `APP_ENV=production`).

## Segurança

Segredos só no `.env` (ignorado pelo Git) — `.env.example` não contém valores. Logs JSON com redaction. Configuração
insegura (`TRADING_MODE=REAL`, `LIVE_TRADING_ENABLED=true`) impede o início ([ADR 0004](docs/adr/0004-modo-paper-demo-e-seguranca.md)).
O LLM nunca executa ordens nem altera limites ([ADR 0005](docs/adr/0005-ollama-sem-autoridade.md)).
Gráficos usam Lightweight Charts, que exibe a atribuição "Charting by TradingView" exigida pela licença — não remova.

## Pendências e limites conhecidos

- **Docker não verificado**: o ambiente de desenvolvimento desta entrega não tinha Docker. `docker compose build/up`,
  healthchecks, imagem Ollama e provisionamento de modelos **não foram executados**. Validado: YAML do Compose (parse),
  Dockerfiles revisados, CI declarado (não executado). Rode `make config && make up` e reporte falhas.
- Migrações e testes de integração foram executados em PostgreSQL 16.2 + pgvector 0.6.2 embutidos (Windows); a stack
  usa PostgreSQL 17 + pgvector 0.8.7 — rode a suíte de integração no CI/Compose para confirmar.
- Redis real não foi usado nos testes (cache/heartbeat testados com dublês); `ready` com Redis só verificado por falha.
- Sem `BRAPI_TOKEN` não há dados reais de mercado da BRAPI (apenas contratos validados contra tickers gratuitos).
- Calendário B3 (feriados/leilões) ainda não existe: frescor usa dias corridos e lacunas só alertam com ≥ 5 dias úteis.
- `/metrics`, RBAC/OIDC, backup/restore: Fase 7. WebSocket e alertas: Fase 4.
