# Runbook — Operação de dados (Fase 1)

## Rotina diária (automática, Celery Beat)

| Job | Agenda (UTC) | Efeito |
|---|---|---|
| `system.heartbeat` | a cada 60 s | prova de vida Beat→worker (readiness/healthcheck do scheduler) |
| `ingest.brapi_eod_daily` | 22:30, seg–sex | candles (últimos 10 dias) e cotação dos instrumentos `tracked` — exige `BRAPI_TOKEN` |
| `ingest.cvm_daily` | 09:00 | cadastro, FCA do ano e índices DFP/ITR do ano |

Exatamente **um** scheduler. Falhas transitórias: até 3 retentativas (60 s, 120 s, 240 s); esgotadas, ou em 401/403,
o job vai a `market.ingestion_dead_letters` (visível em `/data-health` e na tela "Saúde dos dados").

## Diagnóstico

1. Tela **Saúde dos dados** (ou `GET /api/v1/data-health`): última execução por provedor, falhas em 24 h, rastreados obsoletos, DLQ.
2. `docker compose logs -f worker scheduler` (logs JSON com `correlation_id`; segredos redigidos).
3. Tabelas: `market.ingestion_runs` (status `SUCCEEDED|PARTIAL|FAILED|SKIPPED`, `checkpoint` com tickers concluídos/falhos),
   `market.data_quality_issues`, `market.raw_objects`.

## Situações comuns

- **Execuções `SKIPPED` da BRAPI**: `BRAPI_TOKEN` ausente → modo DEMO. Configure o token e reinicie a stack.
- **`ProviderAuthError` (403)**: o plano não inclui o recurso (ex.: `includeRaw`, histórico longo). Ajuste o plano/variáveis.
- **429 recorrente**: reduza a lista de rastreados ou o `BRAPI_MAX_SYMBOLS_PER_CALL`; o plano gratuito observado permite 20 req/min, concorrência 1.
- **Candle `INVALID`/`SUSPECT`**: veja `quality_flags`; INVALID não é servido. Reprocessar (`make backfill`) é seguro.
- **Dados obsoletos**: feriados prolongados podem exceder `EOD_MAX_STALENESS_DAYS` (dias corridos); ajuste se necessário.
- **COTAHIST corrompido** (`trailer informa N registros`): baixe o arquivo novamente; nada é gravado em caso de erro de contrato.

## Reprocessamento

Todos os jobs são idempotentes: repetir `backfill`, `sync-cvm`, `sync-filings` ou `import-cotahist` não duplica registros.
Correções de provedor criam **nova revisão** (a original é mantida).
