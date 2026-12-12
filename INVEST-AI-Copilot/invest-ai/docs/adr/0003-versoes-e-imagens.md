# ADR 0003 — Versões, imagens e matriz de compatibilidade

**Status:** aceito (Fase 0). Versões consultadas em 11/12/2026 (PyPI, npm, Docker Hub, registro Ollama).

| Componente | Versão fixada | Observação |
|---|---|---|
| Python | 3.12 (imagem `python:3.12.16-slim-bookworm@sha256:44cf…`) | Spec 2: 3.12 |
| FastAPI / Pydantic / SQLAlchemy / Alembic | 0.167.0 / 2.14.4 / 2.1.10 / 1.20.1 | `requirements.lock` (runtime) gerado de um venv limpo |
| psycopg / Celery / Redis-py / HTTPX / Tenacity | 3.3.10 / 5.7.0 / 8.2.0 / 0.29.0 / 9.2.1 | — |
| PostgreSQL + pgvector | `pgvector/pgvector:0.8.7-pg17-bookworm@sha256:b513…` | 1.0.0-pg17 existe; escolhida 0.8.7 (linha estável mais testada) até validação da 1.0 |
| Redis | `redis:7.4.12-alpine@sha256:7f7d…` | — |
| Ollama | `ollama/ollama:0.40.22@sha256:d7ed…` | modelos: `qwen3:8b`, `qwen3-embedding:0.6b` (existem no registro oficial; digests de manifesto registrados em `docs/runbooks/ollama.md`) |
| Node / Angular | Node 24.24 (build); Angular 22.3.x exige Node `^22.22.3 \|\| ^24.15.0 \|\| >=26` | `@angular/build` exige TypeScript `>=6.0 <6.1` → **TypeScript 6.0.x** (não 7) |
| Nginx | `nginx:1.30.9-alpine@sha256:f4d8…` | — |
| Lightweight Charts | 5.4.0 | atribuição TradingView exigida pela licença (ver README) |

**Verificado:** ambiente do desenvolvedor usa Python 3.12.10 e Node 26.14.0 (ambos dentro da matriz).
**Não verificado nesta máquina:** execução real das imagens Docker (Docker ausente no host).
Sem `latest`. Atualizações de versão exigem novo ADR/PR com testes.
