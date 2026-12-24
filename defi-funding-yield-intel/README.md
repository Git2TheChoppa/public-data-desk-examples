# DeFi Yield & Perp Funding Rate Scanner (x402, Base USDC)

Pay-per-call x402 v2 API for AI agents. Payments settle in USDC on Base (eip155:8453) to
0xe079A87621f74467A4b3B8411cEe3a1C536245da via the PayAI facilitator (https://facilitator.payai.network).

## Endpoints

| Endpoint | Price | Description |
|---|---|---|
| GET / | free | Service overview |
| GET /health | free | Health + payment config |
| GET /.well-known/x402 | free | x402 discovery catalog (bazaar extensions) |
| GET /openapi.json | free | OpenAPI schema |
| GET /v1/funding-arb | $0.01 USDC | Live perp funding across Hyperliquid, dYdX v4, Gate, Bitget, KuCoin; normalized 8h / annualized APRs; ranked cross-venue funding arb pairs. Query: symbols, min_venues, min_volume_usd (default 1000000), limit |
| GET /v1/defi-yields | $0.01 USDC | DefiLlama yield pools filtered/ranked. Query: chain=Base, min_tvl=1000000, stablecoin_only=false, limit=20, project, exclude_outliers=true |
| GET /v1/yield-arb-snapshot | $0.02 USDC | Top Base stablecoin yields + top funding arb pairs + delta-neutral carry summary. Query: limit=10, min_tvl=1000000 |

Paid routes answer HTTP 402 with a base64 PAYMENT-REQUIRED header (x402 v2, exact scheme, with the
bazaar discovery extension). Retry with a signed PAYMENT-SIGNATURE header.

Upstream data is cached in memory (funding 60 s, DefiLlama yields 300 s).

Funding normalization: each venue rate is converted to per-hour using its funding interval
(Hyperliquid/dYdX 1h; Gate/Bitget/KuCoin per market, usually 8h); funding_rate_8h = hourly * 8,
funding_apr_pct = hourly * 8760 * 100.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else the request base URL.

## Render

Root directory defi-funding-yield-intel, build pip install -r requirements.txt,
start uvicorn app:app --host 0.0.0.0 --port $PORT, health check /health.
