# Plano por fases — INVEST AI

Referência normativa: [ESPECIFICACAO-TECNICA.md](./ESPECIFICACAO-TECNICA.md) e `.github/copilot-instructions.md`.
Este plano é vivo: cada fase só avança com aceite verificável **e** validação humana.

## Grafo de dependências

```mermaid
flowchart LR
  F0[Fase 0 Fundação] --> F1[Fase 1 Dados]
  F1 --> F2[Fase 2 Fundamentos / valuation / técnica / screener]
  F1 --> F3[Fase 3 Ollama + RAG]
  F2 --> F4[Fase 4 Estratégias, risco, semáforos, alertas]
  F3 --> F4
  F4 --> F5[Fase 5 Backtest + paper]
  F5 --> F6[Fase 6 ML walk-forward]
  F5 --> F7[Fase 7 Operação e hardening]
  F6 --> F7
  F7 --> F8[Fase 8 Broker opcional - default OFF]
```

Prioridade do produto (pedido do responsável): seleção de empresas, valuation, sinais de compra/venda,
semáforos, RAG e risco. Corretora real **não** é antecipada (Fase 8, com gate legal e humano).

## Fases, backlog e critérios de aceite

| Fase | Backlog principal | Critérios de aceite (verificáveis) | Bloqueios externos |
|---|---|---|---|
| 0 | Estrutura, FastAPI health/ready, Angular responsivo, PostgreSQL+pgvector, Redis, Celery worker+Beat, Compose, Ollama interno com volume, provisionamento idempotente de modelos, `.env.example`, Alembic, CI, README, Makefile | `ruff`/`mypy`/`pytest` verdes; migrações sobem/descem em PostgreSQL com pgvector; build Angular + testes; `compose config` válido; banner PAPER/DEMO; `LIVE_TRADING_ENABLED=true` e `TRADING_MODE=REAL` impedem a inicialização; nenhum segredo no Git | Docker no host (não instalado aqui): `make up`/healthchecks só verificáveis onde Docker existir |
| 1 | Cadastro de instrumentos/emissores, adapters BRAPI EOD e CVM, importação COTAHIST por arquivo fornecido, cache, raw hash SHA-256, canonical, regras de qualidade, PIT (`available_at`), API de candles/cotação com atraso e origem, gráfico Angular, modo DEMO sinalizado | Importação idempotente; toda resposta com `provider`, `as_of`, `available_at`, `delay_seconds`, `quality_status`; falhas 429/5xx/timeout/obsolescência testadas; sem dado fabricado fora de fixture DEMO marcada | `BRAPI_TOKEN` (dados reais); arquivo COTAHIST fornecido pelo usuário |
| 2 | Fundamentos (CVM), valuation (DCF/múltiplos), técnica, GAP, screener | Testes numéricos com fixtures; casos setoriais; valuation indisponível com denominador inválido; cobertura explícita | Premissas de valuation aprovadas pelo usuário |
| 3 | Ollama + RAG (pgvector) | Modelos baixados; JSON validado (`AiAssessment`); teste de injeção; abstenção sem evidência | Hardware (16 GB RAM mín.) e download dos modelos |
| 4 | Estratégias, risk engine com veto, semáforos, alertas, WebSocket | Máquina de estados consistente; TTL; veto independente; nenhum endpoint live | — |
| 5 | Backtest event-driven e paper com ledger | Custos/fills realistas; benchmark; eventos corporativos; ledger append-only | Dados históricos PIT com delistados |
| 6 | ML walk-forward | Baseline comparado; holdout; calibração; registry; aprovação manual | Amostra suficiente |
| 7 | Operação e hardening | Backup/restauração testados; observabilidade; RBAC/OIDC; testes de falha | IdP, política de backup |
| 8 | Broker opcional | Contrato oficial confirmado; sandbox; conciliação; gate humano e legal; default OFF | Corretora, contrato, parecer legal |

## ADRs

| ADR | Decisão |
|---|---|
| [0001](./adr/0001-monolito-modular.md) | Monólito modular, processos separados |
| [0002](./adr/0002-fontes-e-semantica-temporal.md) | Fontes de dados e semântica temporal point-in-time |
| [0003](./adr/0003-versoes-e-imagens.md) | Versões fixadas, digests e matriz de compatibilidade |
| [0004](./adr/0004-modo-paper-demo-e-seguranca.md) | PAPER/DEMO por padrão, fail-fast e segredos |
| [0005](./adr/0005-ollama-sem-autoridade.md) | Ollama interno sem autoridade financeira |
| [0006](./adr/0006-barras-eod-revisoes-e-disponibilidade.md) | Barras EOD: revisões e disponibilidade point-in-time |

Pendentes (criados na fase correspondente): risk gate (F4), execução/ledger (F5).

## Protocolo de entrega por fase

Ao final: arquivos alterados, decisões, comandos executados com resultado real, testes, pendências, riscos,
próxima fase. Nada é declarado testado sem execução; integrações sem credencial ficam *indisponíveis* ou DEMO.
