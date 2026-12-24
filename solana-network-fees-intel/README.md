# Solana Network, Priority Fees, Jito Tips & Execution Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://solana-network-fees-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index (routes, pricing, data sources) |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/priority-fees-jito` | $0.01 (10000 atomic USDC) | Priority fee percentiles (micro-lamports/CU) from getRecentPrioritizationFees + observed recent-block ComputeBudget fees, 200k-CU swap cost (lamports/SOL/USD), Jito tip floor (25/50/75/95/99th, EMA 50th) in SOL & USD, SOL/USD |
| `GET /v1/epoch-tps-health` | $0.01 (10000 atomic USDC) | Epoch, slotIndex, slotsInEpoch, progress %, slots/time remaining, absolute slot, block height; last 10 performance samples (total & non-vote TPS, vote share, avg slot time); inflation rate; network health label |
| `GET /v1/solana-execution-brief` | $0.02 (20000 atomic USDC) | Congestion regime (low / normal / elevated / congested / extreme), recommended priority fee + Jito tip for standard / fast / urgent landing, agent_brief |

All paid routes work with **zero query parameters**.

### `/v1/priority-fees-jito`
Returns `prioritization_fees_rpc` (getRecentPrioritizationFees with no account filter: the minimum fee to land per recent
slot; p25/p50/p75/p90/p99/max, non_zero_count, sample_size, non_zero_percentiles), `observed_priority_fees_recent_block`
(ComputeBudget `SetComputeUnitPrice` decoded from non-vote transactions in a confirmed block ~40 slots behind the tip),
each with `estimated_cost_standard_swap_200k_cu` (priority fee and total incl. 5,000-lamport base fee, in lamports/SOL/USD),
`jito_tip_floor` (SOL, lamports, USD per percentile; `available: false` if Jito is down), `sol_price`, `cost_model`, `summary`.

### `/v1/epoch-tps-health`
Returns `epoch_info` (incl. estimated_seconds_remaining, estimated_time_remaining_human, estimated_epoch_end_at using the
observed avg slot time), `performance` (latest + averages over 10 samples, recent_samples), `inflation`, `network_health`
(healthy = avg slot time <= 450 ms, slightly_slow <= 550, degraded <= 800, severely_degraded > 800) and a `summary`.

### `/v1/solana-execution-brief`
Returns `congestion_regime`, `congestion_basis`, `network_health`, `recommendations` (standard_landing = p75 priority fee +
Jito p50 tip; fast_landing = p90 priority fee + Jito p75 tip; urgent_landing = p99 fee + Jito p95 tip), `agent_brief`, and the
underlying priority fee, Jito and network blocks.

Congestion (observed p75 micro-lamports/CU): low <= 1,000; normal <= 25,000; elevated <= 150,000; congested <= 1,000,000;
extreme > 1,000,000. One level higher if avg slot time > 600 ms. Falls back to RPC prioritization fees if block sampling fails.

## Upstream sources (public, unauthenticated, no keys)

- Solana JSON-RPC: `https://api.mainnet-beta.solana.com`, fallback `https://solana-rpc.publicnode.com`
- Jito: `https://bundles.jito.wtf/api/v1/bundles/tip_floor`
- Coinbase: `https://api.coinbase.com/v2/prices/SOL-USD/spot`; CoinPaprika fallback `https://api.coinpaprika.com/v1/tickers/sol-solana`

## Data notes

- All upstreams are fetched concurrently (`asyncio.gather`) with an 8 s timeout; snapshot cached 40 s. Each source keeps its
  own cache and serves its last value if a refresh fails; `stale_cache` / `stale_sources` flag this.
- Each RPC call tries mainnet-beta then publicnode; fallbacks and failures are listed in `upstream_errors`, successes in `sources_ok`.
- `/v1/priority-fees-jito` returns 502 only if RPC fees, block sampling and Jito all fail; `/v1/epoch-tps-health` returns 502 if
  epoch, performance and inflation all fail. The brief degrades gracefully with partial data.
- Currently the RPC reports numTransactions == numNonVoteTransactions, so vote_share_pct reads 0.
- Informational only; not financial or trading advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://solana-network-fees-intel.onrender.com.

## Render

Root directory solana-network-fees-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public APIs + fallback simulations
    python smoke_local.py http://127.0.0.1:8421
