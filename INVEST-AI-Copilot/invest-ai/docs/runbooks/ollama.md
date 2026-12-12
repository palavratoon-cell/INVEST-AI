# Runbook — Ollama

## Provisionamento (idempotente)

```bash
make models            # Linux/WSL2
./scripts/dev.ps1 models   # Windows PowerShell
```

O script só executa `ollama pull` para modelos ausentes (compara com `ollama list`). Pode ser repetido sem custo.

## Modelos e digests (registro oficial, consultado em 11/12/2026)

| Modelo | Digest do manifesto |
|---|---|
| `qwen3:8b` | `500a1f067a9f782620b40bee6f7b0c89e17ae61f686b92c24933e4ca4b2b8b41` |
| `qwen3-embedding:0.6b` | `ac6da0dfba84a81fdbfbaf330198c33cd77c4cdfc53e8bc50eb581914a15621d` |

Conferir após o download com `docker compose exec ollama ollama show <modelo>`. Alternativa leve: `qwen3:4b`
(somente após benchmark PT-BR). Não baixar modelos de fontes não confiáveis.

## Recursos

- Ponto de partida: 16 GB de RAM; 32 GB recomendável para a stack completa. O limite do contêiner é `OLLAMA_MEM_LIMIT` (padrão 10g).
- CPU funciona; GPU é opcional: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d` (NVIDIA Container Toolkit).
- Desempenho (tokens/s, VRAM) **não foi medido** — medir no hardware real antes de qualquer promessa.

## Segurança

Sem porta publicada; acessível apenas pela rede `internal`. Não adicionar `ports:` ao serviço `ollama`.
