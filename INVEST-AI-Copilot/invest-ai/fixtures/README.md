# fixtures/

Somente dados **sintéticos e pequenos** (spec 17). Os candles DEMO são gerados de forma determinística por
`backend/app/demo/fixtures.py` (`make seed-demo`) e carregam `is_demo=true`, provider `DEMO`. Os arquivos de contrato
dos provedores ficam em `backend/tests/contracts/` (também sintéticos). Dados reais, modelos e segredos nunca entram no Git.
