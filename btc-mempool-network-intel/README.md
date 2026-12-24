# Bitcoin On-Chain Mempool, Fee & Hashrate Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://btc-mempool-network-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index (routes, pricing, data sources) |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/mempool-fees` | $0.01 (10000 atomic USDC) | Fastest/half-hour/hour/economy/minimum sat/vB, 140-vB native SegWit tx cost (sats/BTC/USD), mempool tx count, vSize, fees, blocks to clear, fee regime |
| `GET /v1/difficulty-hashrate` | $0.01 (10000 atomic USDC) | Tip height, difficulty adjustment progress, estimated retarget % and time, previous retarget, 30d hashrate trend, miner outlook |
| `GET /v1/btc-network-brief` | $0.02 (20000 atomic USDC) | Fee regime (low / normal / elevated / congested / extreme), miner pressure (easing / neutral / tightening), recommended fee tier + broadcast strategy, agent brief |

All paid routes work with **zero query parameters**.

### `/v1/mempool-fees`
Returns `fees_sat_vb` (fastestFee, halfHourFee, hourFee, economyFee, minimumFee) and `fees_source`,
`fee_tiers_standard_segwit` (per tier: sat/vB, target, fee in sats/BTC/USD for a 140-vB P2WPKH 1-in/2-out tx),
`btc_price` (Coinbase, CoinPaprika fallback), `mempool` (tx_count, vsize_vb, vsize_vmb, total_fee_btc, total_fee_usd,
estimated_blocks_to_clear = vSize / 1,000,000 vB, estimated hours, average fee, top fee histogram buckets),
`fee_regime` and a `summary`.

### `/v1/difficulty-hashrate`
Returns `tip_height`, `difficulty_adjustment` (progress_pct, estimated_retarget_change_pct, remaining_blocks,
remaining_time_seconds/human, estimated_retarget_at ISO-8601 UTC, previous_retarget_pct, next_retarget_height,
avg block time), `hashrate_30d` (current / 7d avg / 30d avg EH/s, 30d % change = mean of last 3 daily averages vs first 3,
current difficulty, adjustments in the window, last 7 daily averages), `miner_outlook` and a `summary`.

### `/v1/btc-network-brief`
Combines both views: `fee_regime`, `miner_pressure`, `recommended_fee_tier` + `recommended_fee_sat_vb`,
`broadcast_strategy`, `agent_brief`, plus the underlying fees, mempool, difficulty and hashrate blocks.

Fee regime: low = fastest < 5 sat/vB, normal = 5-15, elevated = 15-50 (or < 15 with backlog >= 60 blocks),
congested = 50-150, extreme >= 150. Miner outlook: easing if estimated retarget <= -2% (30d hashrate <= -5% adds weight),
tightening if >= +2% (>= +5% hashrate adds weight), else neutral.

## Upstream sources (public, unauthenticated, no keys)

- mempool.space: `https://mempool.space/api/v1/fees/recommended`, `/api/mempool`, `/api/v1/difficulty-adjustment`,
  `/api/v1/mining/hashrate/1m`, `/api/blocks/tip/height`
- blockstream.info (fallback): `https://blockstream.info/api/fee-estimates` (targets 1/3/6/144/1008 mapped to tiers),
  `/api/mempool`, `/api/blocks/tip/height`
- Coinbase: `https://api.coinbase.com/v2/prices/BTC-USD/spot`
- CoinPaprika (fallback): `https://api.coinpaprika.com/v1/tickers/btc-bitcoin`

## Data notes

- All upstreams are fetched concurrently (`asyncio.gather`) with a 6 s timeout; snapshot cached 45 s. Each source keeps its
  own cache and serves its last value if a refresh fails; `stale_cache` / `stale_sources` flag this.
- Per-source failures are listed in `upstream_errors`, successes in `sources_ok`. Cold responses finish in under 1 s.
- If fees and mempool are both unavailable, `/v1/mempool-fees` returns 502; if difficulty and hashrate are both
  unavailable, `/v1/difficulty-hashrate` returns 502. The brief degrades gracefully with partial data.
- Informational only; not financial or trading advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://btc-mempool-network-intel.onrender.com.

## Render

Root directory btc-mempool-network-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public APIs + fallback simulations
    python smoke_local.py http://127.0.0.1:8421
