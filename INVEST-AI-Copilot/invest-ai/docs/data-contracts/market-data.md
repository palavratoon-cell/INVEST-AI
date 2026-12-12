# Contratos de dados — Fase 1

Fontes verificadas em 11/12/2026. Endpoints **não** são inventados; divergências encontradas contra as APIs reais
estão listadas em cada seção. Contratos automatizados: `backend/tests/contracts/` (fixtures sintéticas) e
`test_live_providers.py` (opt-in, somente leitura, contra os provedores reais).

## BRAPI (fornecedor de dados — não é corretora)

OpenAPI oficial: <https://brapi.dev/swagger/latest.json>. Auth: `Authorization: Bearer <BRAPI_TOKEN>` (nunca na URL).

| Uso | Rota | Observações verificadas |
|---|---|---|
| Cadastro | `GET /api/v2/tickers?page&limit&sortBy&sortOrder` | Pública (sem token). Paginada (`pagination.hasNextPage`). `subType` pode vir `null` na API real (o OpenAPI diz obrigatório): tratado como fora de escopo. Fundos (FII/FIDC…) ignorados. |
| Candles | `GET /api/v2/stocks/historical?symbols&interval=1d&startDate&endDate&sortOrder=asc[&includeRaw=true]` | `date` = Unix (s) à 00:00 America/Sao_Paulo. Sem `raw*` (plano Pro) o OHLC pode estar ajustado → `price_basis=PROVIDER_UNSPECIFIED`. `volume` em quantidade. |
| Cotação | `GET /api/v2/stocks/quote?symbols=A,B` | `regularMarketTime` ISO-8601 UTC (fechamento 21:00Z). Máx. de símbolos por plano: `BRAPI_MAX_SYMBOLS_PER_CALL`. |

Limites observados: concorrência 1, janela de taxa 20/min (plano gratuito) com cabeçalhos `ratelimit-*`/`Retry-After`.
O adapter serializa chamadas, faz retry com jitter em 429/5xx/rede (respeita `Retry-After`), circuit breaker e cache Redis
(cotação 60 s, histórico 15 min, cadastro 1 h). 401/403 não são retentados e vão à DLQ.

## CVM Dados Abertos (sem token)

| Dataset | URL | Uso |
|---|---|---|
| Cadastro | `/dados/CIA_ABERTA/CAD/DADOS/cad_cia_aberta.csv` | Emissores (CNPJ, CD_CVM, situação, setor). CNPJ repete (uma linha por responsável): escolha determinística por `DT_INI_SIT`. |
| FCA | `/dados/CIA_ABERTA/DOC/FCA/DADOS/fca_cia_aberta_AAAA.zip` → `..._valor_mobiliario_AAAA.csv` | Ticker ↔ CNPJ com `Data_Inicio/Fim_Negociacao` (vigência). Só `Mercado=Bolsa`; ON/PN/Units/BDR. Maior `Versao` vence. |
| DFP / ITR | `/dados/CIA_ABERTA/DOC/{DFP\|ITR}/DADOS/{dfp\|itr}_cia_aberta_AAAA.zip` → `<cat>_cia_aberta_AAAA.csv` | Índice dos documentos (protocolo `ID_DOC`, `VERSAO`, `DT_REFER`, `DT_RECEB`, `LINK_DOC`). Demonstrações (DRE/BPA/BPP…) entram na Fase 2. |

CSV em ISO-8859-1, separador `;`. `DT_RECEB` só tem a data → `available_at` = início do dia seguinte em São Paulo
(`availability_basis=NEXT_DAY_START_SP`). Lotes podem atrasar; reprocessar é idempotente (`UNIQUE(category, protocol_id)`).

## B3 COTAHIST (somente arquivo fornecido)

Layout oficial (B3, rev. 02): registros `00` header, `01` cotação (245 colunas), `99` trailer com total. Importação valida
header e total (arquivo truncado/corrompido é rejeitado). Padrão: mercado à vista (`TPMERC=010`), `CODBDI=02`, espécies
ON/PN/UNT/CI. Preços `(11)V99` ÷ `FATCOT`, convertidos com `Decimal`. **Não ajustado por proventos** (`price_basis=RAW`).
Volume = `QUATOT` (quantidade). ISIN identifica o papel: ticker renomeado → mesmo instrumento (`ticker_history`);
mesmo ticker com ISIN diferente → instrumento distinto.

## Envelope e tempo (spec 3.1)

Cada observação persistida carrega: `provider`, `event_time`, `published_at`, `available_at`, `ingested_at`, `source_url`
(via `raw_object`), `revision`, `raw_hash` (SHA-256 do corpo), `quality_status`, `license_scope` (na resposta da API).

`available_at` das barras EOD (ver [ADR 0006](../adr/0006-barras-eod-revisoes-e-disponibilidade.md)):

| Situação | `available_at` | `availability_basis` |
|---|---|---|
| Capturado até `event_time + EOD_AVAILABILITY_LAG_HOURS` | momento da captura | `OBSERVED` |
| Histórico capturado depois | `event_time + lag` (aproximação conservadora) | `ESTIMATED_LAG` |
| Correção de uma barra já conhecida (nova revisão) | momento da captura | `OBSERVED_REVISION` |

`event_time` do candle = 18:00 America/Sao_Paulo do pregão (fechamento regular aproximado).

## Regras de qualidade (`app/data_quality/rules.py`)

ERROR → `INVALID` (gravado, **nunca servido**, contado em `excluded_invalid`): `FUTURE_BAR`, `MISSING_CLOSE`,
`PRICE_NON_POSITIVE`, `OHLC_INCOHERENT`, `NEGATIVE_VOLUME`, cotação sem preço / no futuro.
WARNING → `SUSPECT` (servido, sinalizado): `INCOMPLETE_OHLC`, `ZERO_VOLUME`, `SCALE_JUMP` (razão > 5× vs. fechamento anterior),
`DUPLICATE_IN_PAYLOAD`, `DATA_GAP` (≥ 5 dias úteis sem candle), `PROVIDER_DIVERGENCE` (fechamento bruto difere
> `DIVERGENCE_TOLERANCE_PCT` entre provedores; B3 tem prioridade na resposta e nada é substituído em silêncio).
INFO: `PRICE_BASIS_UNSPECIFIED`. Frescor: `STALE` quando o último candle excede `EOD_MAX_STALENESS_DAYS` (dias corridos).

## API interna (`/api/v1`)

| Rota | Resposta |
|---|---|
| `GET /instruments?search&asset_type&active&tracked&limit&offset` | Página de instrumentos (`is_demo`, `last_bar_date`, emissor). |
| `GET /instruments/{id}` | Instrumento. 404 `INSTRUMENT_NOT_FOUND`. |
| `GET /market/{id}/bars?interval=1d&start&end&as_of&provider&limit` | Candles + `providers`, `as_of`, `last_available_at`, `delay_seconds`, `freshness`, `excluded_invalid`, `price_basis_note`, `license_scope`. Valores monetários como **string**. `as_of` exige fuso e não pode ser futuro (422 `AS_OF_NAIVE`/`AS_OF_FUTURE`); retorna a última revisão com `available_at <= as_of`. |
| `GET /market/{id}/quote?as_of` | Cotação com `ingestion_delay_seconds`, `age_seconds`, `freshness`, qualidade. 404 `NO_DATA` se não houver. |
| `GET /data-health` | Estado por provedor (última execução/sucesso/falhas 24 h), cobertura, ocorrências de qualidade e DLQ. |

Erros: `{ "code", "message", "correlation_id" }`. O cabeçalho `X-Correlation-ID` é aceito (formato validado) e devolvido.
