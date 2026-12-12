#!/bin/sh
# Provisionamento idempotente dos modelos Ollama (spec 9.2).
# Executa dentro do contêiner ollama-init; só baixa o que ainda não existe no volume.
# Modelos vêm exclusivamente do registro oficial do Ollama.
set -eu

OLLAMA_HOST="${OLLAMA_HOST:-http://ollama:11434}"
export OLLAMA_HOST
MODELS="${OLLAMA_CHAT_MODEL:-qwen3:8b} ${OLLAMA_EMBED_MODEL:-qwen3-embedding:0.6b}"

installed="$(ollama list | awk 'NR>1 {print $1}')"

for model in $MODELS; do
  if printf '%s\n' "$installed" | grep -Fxq "$model"; then
    echo "[ok] $model já instalado — nada a fazer"
  else
    echo "[pull] $model"
    ollama pull "$model"
  fi
done

echo "Modelos disponíveis:"
ollama list
