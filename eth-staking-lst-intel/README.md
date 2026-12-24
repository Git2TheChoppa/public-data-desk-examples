# Ethereum Beacon Staking, LST Pegs & Yield Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://eth-staking-lst-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index (routes, pricing, data sources) |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/lst-pegs-yields` | $0.01 (10000 atomic USDC) | stETH, wstETH, rETH, cbETH, weETH, mETH, sfrxETH prices, market ratio vs ETH, canonical on-chain redemption rate, discount/premium vs redemption (bps) with arb-watch flags, staking APY (current + 30d mean) |
| `GET /v1/staking-share-flows` | $0.01 (10000 atomic USDC) | TVL (USD) and estimated ETH staked, 1d/7d/30d TVL change, 7d/30d ETH-denominated change, market share across top ETH liquid staking / restaking protocols, HHI, Lido share vs 33.3%, beacon epoch/finality |
| `GET /v1/eth-staking-brief` | $0.02 (20000 atomic USDC) | Regime label, peg dislocations (>15 bps arb watch), yield leader/spread, concentration risk, 7d flows, beacon stats, agent_brief |

All paid routes work with **zero query parameters**.

### `/v1/lst-pegs-yields`
Per token: `price_usd`, `market_ratio_vs_eth`, `market_premium_vs_1_eth_bps`, `canonical_redemption_rate_eth`,
`canonical_rate_method`, `discount_premium_vs_redemption_bps`, `flag` (`near_peg`, `discount_arb_watch`, `premium_watch`,
`unknown`), `apy_pct`, `apy_mean_30d_pct`. Plus `yield_summary` (leader, lowest, spread in bps) and `largest_discount`.

- stETH is rebasing (1 stETH targets 1 ETH), so its peg is measured against 1.0 ETH.
- wstETH, rETH, cbETH, weETH, mETH and sfrxETH are exchange-rate accruing, so the peg measure is
  market ratio / canonical redemption rate. Rates are read with `eth_call`: wstETH `stEthPerToken()`, rETH
  `getExchangeRate()`, cbETH `exchangeRate()`, weETH `getRate()`, mETH `mETHToETH(1e18)` on the Mantle staking contract
  `0xe3cBd06D7dadB3F4e6557bAb7EdD924CD1489E8f`, sfrxETH `pricePerShare()`.
- If an `eth_call` fails, that token still reports its market ratio and the peg flag becomes `unknown`.

### `/v1/staking-share-flows`
Tracks Lido, Binance Staked ETH, ether.fi, Rocket Pool, StakeWise V3, Kelp, Liquid Collective, Mantle Staked ETH,
Coinbase Wrapped Staked ETH, Frax Ether, Stader, stake.link and Swell. TVL is DefiLlama Ethereum-chain TVL; market shares
are over these tracked protocols. ETH staked comes from DefiLlama's Ethereum token breakdown (ETH + WETH + STETH), or
TVL / ETH price when unavailable. `eth_staked_change_*` removes ETH price moves; `tvl_usd_change_*` includes them.
HHI = sum of squared market-share percentages (0-10000).

### `/v1/eth-staking-brief`
`regime`: `peg_stable` (no LST beyond ±15 bps), `peg_dislocation` (one or more beyond ±15 bps, fewer than two discounts),
`lst_discount_stress` (two or more LSTs discounted more than 15 bps). `concentration_risk`: `elevated` if Lido share > 33.3%,
`moderate` if within 3 pp below, else `low`.

## Upstream sources (public, unauthenticated, no keys)

- DefiLlama coins: `https://coins.llama.fi/prices/current/...`
- Ethereum JSON-RPC: `https://ethereum-rpc.publicnode.com`, fallback `https://cloudflare-eth.com`
- DefiLlama yields: `https://yields.llama.fi/pools`
- DefiLlama protocols: `https://api.llama.fi/protocols`, `https://api.llama.fi/protocol/{slug}`
- Beacon chain: `https://beaconcha.in/api/v1/epoch/latest` (currently requires an API key and returns 401), fallback
  `https://ethereum-beacon-api.publicnode.com`, then `https://lodestar-mainnet.chainsafe.io`
- Coinbase: `https://api.coinbase.com/v2/prices/ETH-USD/spot` (ETH/USD fallback)

## Data notes

- Upstreams are fetched concurrently (`asyncio.gather`) with a 12 s timeout. Each source has its own in-memory cache
  (90 s; protocol history 30 min) and serves its last value if a refresh fails; `stale_cache` / `stale_sources` flag this.
- `sources_ok` and `upstream_errors` report fallbacks (for example the beaconcha.in 401 and the Beacon API fallback).
- `/v1/lst-pegs-yields` returns 502 if LST prices are unavailable; `/v1/staking-share-flows` returns 502 if protocol TVL is
  unavailable; the brief degrades gracefully with partial data.
- Prices are DefiLlama aggregated prices, not executable quotes. Informational only; not financial or trading advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://eth-staking-lst-intel.onrender.com.

## Render

Root directory eth-staking-lst-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public APIs + fallback simulations
    python smoke_local.py http://127.0.0.1:8421
