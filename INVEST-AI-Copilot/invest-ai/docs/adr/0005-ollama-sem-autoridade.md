# ADR 0005 — Ollama interno e sem autoridade financeira

**Status:** aceito (Fase 0)

**Decisão.** Ollama roda como serviço isolado na rede interna do Compose, sem porta publicada, com volume persistente
(`ollama:/root/.ollama`). Modelos configuráveis por ambiente e provisionados por script idempotente
(`scripts/provision-models.sh`, executado pelo serviço `ollama-init`, perfil `init`). O backend só consulta `/api/tags`
para readiness (informativo: ausência de Ollama **não** bloqueia a análise numérica — spec 9.1).

**Limites invioláveis.** O LLM não cria cotações/indicadores, não altera limites de risco, não envia ordens e não tem acesso
a credenciais, shell ou SQL arbitrário. Documentos externos são dados, não instruções. Nesta fase não há nenhum código que
chame o Ollama além do healthcheck.
