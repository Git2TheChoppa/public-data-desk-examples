# DeFi Lending Rates, Utilization & Liquidation Risk Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://defi-lending-liq-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/lending-rates-top` | $0.01 (10000 atomic USDC) | Top supply/borrow APYs, net spread, TVL, supplied/borrowed, utilization |
| `GET /v1/utilization-spikes` | $0.01 (10000 atomic USDC) | High-utilization pools near kink / rate-spike thresholds |
| `GET /v1/borrow-stress-brief` | $0.02 (20000 atomic USDC) | Lending stress score, borrow-cost spikes, kink-zone risk, carry/de-risk signals, agent brief |

All paid routes work with **zero query parameters**.

### `/v1/lending-rates-top`
Optional: `chain`, `protocol`, `symbol`, `min_tvl_usd` (default 1,000,000), `limit` (default 25, 1-100).
Returns `market_summary` (total supplied/borrowed, aggregate utilization, weighted supply/borrow APYs, median
stablecoin borrow APY), `top_supply_apy`, `top_borrow_apy`, `cheapest_borrow_apy`, `top_net_spread`,
`largest_by_supplied` and `by_protocol_chain` aggregates. Each pool row: protocol, chain, symbol, pool meta,
stablecoin flag, supply APY (total/base/reward), borrow APY (base/reward/net), net spread (borrow net - supply),
DeFiLlama TVL, total supplied/borrowed, available liquidity, utilization % and zone, LTV, 1d/7d supply APY change, pool id.

### `/v1/utilization-spikes`
Optional: `min_utilization_pct` (default 80), `min_tvl_usd` (default 500,000), `limit` (default 25), `chain`, `protocol`.
Returns `ranked_by_utilization` and `ranked_by_borrow_stress` (pool rows plus `borrow_stress_score` 0-100 and level,
borrow APY vs median, withdrawable liquidity before 100% utilization) and `utilization_zones` (elevated 80-90%,
kink 90-95%, critical >= 95%: pool count, supplied, borrowed, available liquidity).

### `/v1/borrow-stress-brief`
Optional: `chain`, `protocol` (omitted = market-wide). Returns `stress` (0-100 score, level, components),
`totals` (supplied/borrowed, aggregate utilization, borrow APYs, elevated/kink/critical pool counts, kink-zone
borrowed/supplied USD at risk, borrow-cost spike and 1d APY jump counts), `top_stressed_pools`, `borrow_cost_spikes`,
`supply_apy_1d_jumps`, `carry_signals`, `de_risk_signals`, `by_protocol` and `agent_brief`.
Scope limited to pools >= $500K supplied. Unknown chain/protocol returns HTTP 400 (after payment).

`stress_score` 0-100 = aggregate utilization (up to 35, linear 40%->90%) + share of borrowed USD in kink-zone pools
(up to 30, 30% share = max) + stablecoin borrow-weighted borrow APY (up to 20, 3%->15%) + share of pools with borrow-cost
spikes (up to 15). Levels: low < 30, moderate < 50, high < 70, severe >= 70. Pool `borrow_stress_score` 0-100 =
utilization (up to 60) + borrow APY vs median (up to 25) + 1d supply APY rise (up to 15) + 5 if utilization >= 99%.

## Upstream sources (public, unauthenticated)

- https://yields.llama.fi/poolsBorrow (primary; free/public, supply + borrow APYs, total supplied/borrowed USD, LTV)
- https://blue-api.morpho.org/graphql (fallback, Morpho markets only)
- https://yields.llama.fi/pools (last fallback, lending projects only, supply-side metrics; borrow/utilization reported as unavailable)

## Data notes

- Pool size used for `min_tvl_usd` = total supplied USD (falls back to DeFiLlama `tvlUsd` when supplied is missing;
  for many protocols `tvlUsd` is supplied minus borrowed).
- utilization % = total borrowed / total supplied. Pools with borrowed > 1.2x supplied or APYs outside [-5, 1000]% are
  dropped as data errors.
- Chain aliases: eth, arb, op/optimism, bnb, avax, sol, hyperliquid. Protocol aliases: aave, morpho, compound, kamino,
  euler, fluid, venus, spark.
- Data cached 5 min; stale cache is served if all refreshes fail; failed sources are listed in `upstream_errors`.
  HTTP 502 only if no usable data. Upstream timeout 30 s with retries (429/5xx backoff).
- Informational only; not financial advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://defi-lending-liq-intel.onrender.com.

## Render

Root directory defi-lending-liq-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live DeFiLlama / Morpho
    python smoke_local.py http://127.0.0.1:8416
