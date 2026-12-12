# ADR 0004 — PAPER/DEMO por padrão, fail-fast e proteção de segredos

**Status:** aceito (Fase 0)

**Decisão.**
- `TRADING_MODE ∈ {PAPER, DEMO}`; `REAL` e `LIVE_TRADING_ENABLED=true` **impedem a inicialização** (validação Pydantic).
- Não existe endpoint, adapter ou credencial de corretora nesta versão. `/api/v1/system/status` expõe salvaguardas.
- `data_source_mode`: `PROVIDER` somente com `BRAPI_TOKEN`; senão `DEMO` — o banner PAPER/DEMO descreve isso ao usuário.
- Segredos: apenas em `.env` (ignorado pelo Git, permissão restrita) ou secret store; `SecretStr`; logs JSON com redaction
  (tokens, Bearer, credenciais em URL, valores conhecidos de segredos); `.env.example` sem valores.
- Containers: Postgres/Redis/Ollama sem porta publicada; só o Nginx publica em `127.0.0.1`.
  Backend roda como usuário não-root, `no-new-privileges`, `cap_drop: ALL`.

**Consequências.** Habilitar dinheiro real exigirá mudança de código, nova fase (8), ADR, gate humano e legal.
