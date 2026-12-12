# ADR 0001 — Monólito modular com processos separados

**Status:** aceito (Fase 0)

**Contexto.** A especificação (seções 2 e 17) pede começar simples, com contratos claros entre módulos.

**Decisão.** Um único código Python (`backend/app`) executado em quatro processos da mesma imagem:
API (uvicorn), worker Celery, scheduler Celery Beat e job de migração. Dependências unidirecionais:
`api → domain/services → repositories/providers`; o domínio não importa FastAPI, Ollama nem Celery.
Frontend Angular servido por Nginx, que também faz proxy de `/api`.

**Consequências.** Deploy simples e testável localmente; sem microsserviços, Kafka ou Airflow (adoção futura exige ADR).
Exatamente uma instância de scheduler. PostgreSQL é a fonte de verdade; Redis é broker/cache descartável.
