# ADR 0006 — Barras EOD: revisões e disponibilidade point-in-time

**Status:** aceito (Fase 1)

**Contexto.** Spec 3.2 exige `available_at <= as_of`, correções sem apagar a versão original e `known_at` real ou
aproximação conservadora documentada. Provedores gratuitos/baratos não informam quando cada candle foi publicado.

**Decisão.**
1. Chave canônica `(instrument_id, interval, bar_date, provider, revision)`; `content_hash` dos campos normalizados
   (NUMERIC(24,8) preços / (28,4) volume) detecta mudança. Mesmo hash → nada é gravado (idempotência);
   hash diferente → **nova revisão**, a anterior permanece.
2. `available_at`: `OBSERVED` (captura ao vivo), `ESTIMATED_LAG` (histórico: fechamento 18:00 BRT + 12 h por padrão) ou
   `OBSERVED_REVISION` (correção posterior: o instante em que a correção foi vista). Consultas com `as_of` retornam a
   última revisão **disponível naquele instante** — correções futuras não vazam para o passado.
3. Prioridade entre provedores por data: B3 (COTAHIST) > BRAPI > DEMO; só entre barras não-`INVALID`. Divergência
   > tolerância gera `PROVIDER_DIVERGENCE`; nada é sobrescrito.
4. Base de preço explícita: `RAW` ou `PROVIDER_UNSPECIFIED` (BRAPI sem `includeRaw`). Preço de ordem/caixa exigirá `RAW`.
5. Raw: corpo original em disco endereçado por SHA-256 (`RAW_STORAGE_DIR`), metadados em `market.raw_objects`
   (única por provedor+tipo+hash). Arquivo existente nunca é regravado.

**Consequências.** Backtests (Fase 5) poderão filtrar por `available_at`. Limitação: o lag de 12 h é uma aproximação, não
um horário real de publicação; amostras que exijam rigor maior devem usar lag configurado maior ou ser excluídas.
