# DeFi Protocol Revenue, Fees & DEX Volume Intel (x402, Base USDC)

Pay-per-call x402 v2 API for AI agents. Payments settle in USDC on Base (eip155:8453) to
0xe079A87621f74467A4b3B8411cEe3a1C536245da via the PayAI facilitator (https://facilitator.payai.network).

## Endpoints

| Endpoint | Price | Description |
|---|---|---|
| GET / | free | Service overview |
| GET /health | free | Health + payment config |
| GET /.well-known/x402 | free | x402 discovery catalog (bazaar extensions) |
| GET /openapi.json | free | OpenAPI schema |
| GET /v1/protocol-revenue | $0.01 USDC | 24h/7d/30d fees and protocol revenue per protocol, revenue-to-fee take rate, 1d/7d/1m change, 7d momentum, market totals, top categories. Query: chain, category, limit=30 |
| GET /v1/dex-volume-leaders | $0.01 USDC | 24h/7d/30d DEX spot volume, market share %, 1d/7d/1m change, momentum, parent-protocol aggregation, top chains by 24h volume, top 1d gainers. Query: chain, limit=30 |
| GET /v1/fee-efficiency-screen | $0.02 USDC | Fees/revenue joined with TVL, token market cap and DEX volume: annualized fees/TVL and revenue/TVL yield, P/F and P/S multiples, take rate, momentum; lowest P/F and P/S lists. Query: min_tvl_usd=10000000, limit=30 |

Paid routes answer HTTP 402 with a base64 PAYMENT-REQUIRED header (x402 v2, exact scheme, with the
bazaar discovery extension and output schema). Retry with a signed PAYMENT-SIGNATURE header.

## Data sources

- Fees: https://api.llama.fi/overview/fees?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true
- Revenue: same URL + &dataType=dailyRevenue
- DEX volume: https://api.llama.fi/overview/dexs?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true
- Per-chain views: https://api.llama.fi/overview/fees/{chain} and https://api.llama.fi/overview/dexs/{chain}
- Protocols TVL / mcap: https://api.llama.fi/protocols
- Parent-protocol token market caps: https://api.llama.fi/lite/protocols2 (parentProtocols[].mcap); optional, falls back to child mcaps

## Data notes

- revenue_to_fee_take_rate = revenue / fees for the same window.
- Annualized = 30d value * 365/30 (falls back to 24h*365).
- fees_to_tvl_yield_pct = annualized fees / TVL * 100.
- P/F = mcap / annualized fees, P/S = mcap / annualized revenue. When the mcap belongs to a parent protocol
  (mcap_scope=parent), it is divided by the parent's combined annualized fees/revenue across its children.
- Momentum and scores are transparent heuristics described in each response's `methodology`; not financial advice.
- Caching: all upstream responses cached in memory for 120 s (payloads slimmed to used fields).

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else the request base URL.

## Render

Root directory defi-fees-dex-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live DefiLlama APIs
    python smoke_local.py http://127.0.0.1:8409
