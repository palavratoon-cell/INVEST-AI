# ADR 0002 — Fontes de dados e semântica temporal

**Status:** aceito (Fase 0; detalhado na Fase 1)

**Contexto.** Spec seções 3.1–3.2: dados point-in-time, `available_at <= as_of`, fonte e hora em toda análise.

**Decisão.**
- Cada observação carrega `event_time`, `published_at`, `available_at`, `ingested_at`, `provider`, `raw_hash`, `revision`.
- Raw imutável (SHA-256 do corpo original) → staging → canonical (dedupe, versões, nunca sobrescreve a versão original).
- Quando a publicação real é desconhecida, `available_at` usa **aproximação conservadora documentada**
  (ex.: EOD BRAPI = momento da coleta; COTAHIST = fim do dia do pregão + lag configurável; CVM = `DT_RECEB` + 1 dia).
- Fontes autorizadas na Fase 1: BRAPI (API oficial, token), CVM Dados Abertos, B3 COTAHIST **somente por arquivo fornecido**
  (o hub público da B3 veda coleta automatizada). Sem token BRAPI: DEMO explícito com fixtures sintéticas.
- Dados divergentes entre fontes geram `data_quality_issues`; nunca substituição silenciosa.
- Dados obsoletos ou inválidos **bloqueiam** consumo por sinais (`quality_status` ≠ `VALID`).

**Consequências.** Backtests e RAG futuros podem filtrar por `available_at`. Custo: mais colunas e testes de contrato.
