# Stablecoin Depeg, Bridge TVL & Chain Flow Intel (x402, Base USDC)

Pay-per-call x402 v2 API for AI agents. Payments settle in USDC on Base (eip155:8453) to
0xe079A87621f74467A4b3B8411cEe3a1C536245da via the PayAI facilitator (https://facilitator.payai.network).

## Endpoints

| Endpoint | Price | Description |
|---|---|---|
| GET / | free | Service overview |
| GET /health | free | Health + payment config |
| GET /.well-known/x402 | free | x402 discovery catalog (bazaar extensions) |
| GET /openapi.json | free | OpenAPI schema |
| GET /v1/stablecoin-peg-risk | $0.01 USDC | Peg deviation (bps), 1d/7d/30d supply change, circulating mcap, peg type/mechanism, ranked depeg risk alerts. Query: min_mcap_usd=10000000 limit=30 |
| GET /v1/bridge-flows | $0.01 USDC | 24h/7d/30d bridge volume per bridge and total, per-chain breakdown, chain net flow (incoming - outgoing) momentum. Query: limit=25 |
| GET /v1/chain-capital-rotation | $0.02 USDC | Chain TVL + stablecoin supply + bridge net flow combined into a ranked capital rotation / inflow-outflow report across L1s/L2s. Query: limit=25 |

Paid routes answer HTTP 402 with a base64 PAYMENT-REQUIRED header (x402 v2, exact scheme, with the
bazaar discovery extension and output schema). Retry with a signed PAYMENT-SIGNATURE header.

## Data sources

- Stablecoins: https://stablecoins.llama.fi/stablecoins?includePrices=true
- Stablecoin chain caps: https://stablecoins.llama.fi/stablecoinchains
- Chain TVL: https://api.llama.fi/v2/chains
- Bridges: https://bridges.llama.fi/bridges?includeChains=true is tried first. DefiLlama retired the legacy
  bridges.llama.fi host in Nov 2026 (HTTP 503; pro-api returns 410), so the service automatically falls back to
  DefiLlama's replacement free endpoint https://api.llama.fi/overview/bridges, plus
  dataType=dailyIncomingVolume and dataType=dailyOutgoingVolume for directional (net) flows. The response
  `source` field reports which one was used.
- FX reference rates for non-USD pegs (EUR, GBP, JPY, ...): https://api.frankfurter.app/latest?from=USD
  (fallback https://open.er-api.com/v6/latest/USD).

## Data notes

- peg_deviation_bps = (price_usd / peg_reference_usd - 1) * 10000. Null when no price or variable peg.
- Depeg risk score (0-100) and chain rotation score (-100..100) are transparent heuristics described in each
  response's `methodology`; not financial advice.
- Per-chain bridge breakdown covers 24h and 30d (DefiLlama publishes per-bridge chain breakdowns for those windows).
- Caching: all upstream responses cached in memory for 120 s.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else the request base URL.

## Render

Root directory stablecoin-chain-flow-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live DefiLlama APIs
    python smoke_local.py http://127.0.0.1:8408
