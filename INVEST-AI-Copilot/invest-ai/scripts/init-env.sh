#!/bin/sh
# Cria .env a partir de .env.example com POSTGRES_PASSWORD aleatória. Idempotente: não sobrescreve.
set -eu
cd "$(dirname "$0")/.."

if [ -f .env ]; then
  echo ".env já existe — mantido sem alterações."
  exit 0
fi

if command -v openssl >/dev/null 2>&1; then
  password="$(openssl rand -hex 24)"
else
  password="$(head -c 24 /dev/urandom | od -An -tx1 | tr -d ' \n')"
fi

umask 077
sed "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=${password}/" .env.example > .env
echo ".env criado (permissão restrita). Informe BRAPI_TOKEN nele para sair do modo DEMO."
