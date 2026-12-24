# DeFi Restaking, LRT Pegs & Yield Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://restaking-lrt-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index (routes, pricing, data sources) |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/restaking-tvl-share` | $0.01 (10000 atomic USDC) | TVL (USD), 1d/7d growth, chain breakdown and market share for base restaking (EigenLayer, Symbiotic, Karak) and liquid restaking (Ether.fi, Kelp DAO, Renzo, Puffer, Swell, Mellow, Bedrock); HHI, leader share and top-3 share per layer |
| `GET /v1/lrt-pegs-yields` | $0.01 (10000 atomic USDC) | weETH, ezETH, rsETH, pufETH, rswETH prices, market ratio vs ETH, canonical on-chain redemption rate, discount/premium vs canonical rate (bps) with depeg-watch flags (>20 bps), LRT APYs and spread vs Lido stETH |
| `GET /v1/restaking-risk-brief` | $0.02 (20000 atomic USDC) | Regime label, LRT depeg opportunities (>20 bps), LRT yield spreads vs base ETH staking, base + LRT concentration risk (HHI + leader share), agent_brief |

All paid routes work with **zero query parameters**.

### `/v1/restaking-tvl-share`
Source: DefiLlama `https://api.llama.fi/protocols` (JSON API only). Each layer reports `protocols[]` with `tvl_usd`,
`tvl_change_1d_pct`, `tvl_change_7d_pct`, `chain_breakdown`, `market_share_pct`, plus layer `total_tvl_usd`,
TVL-weighted 1d/7d change, `leader`, `leader_share_pct`, `top3_share_pct`, `hhi`, `hhi_label`.
Market share is within each layer; LRT deposits are largely restaked into base layers, so the layers overlap and must not be summed.
EigenLayer is tracked via DefiLlama slug `eigencloud`; Karak via `opengdp-shared-security` (OpenGDP Shared Security, formerly Karak).
HHI = sum of squared market-share percentages (0-10000): <1500 unconcentrated, 1500-2500 moderate, >2500 highly concentrated.

### `/v1/lrt-pegs-yields`
Per token: `price_usd`, `market_ratio_vs_eth`, `market_premium_vs_1_eth_bps`, `canonical_redemption_rate_eth`,
`canonical_rate_method`, `discount_premium_vs_redemption_bps`, `flag` (`near_peg`, `discount_depeg_watch`, `premium_watch`,
`unknown`), `apy_pct`, `apy_mean_30d_pct`, `apy_spread_vs_lido_steth_bps`. Plus `lido_steth_benchmark`, `yield_summary`,
`largest_discount`, `largest_deviation`.

Canonical rates are read with `eth_call` (verified live):
- weETH `getRate()` on `0xCd5fE23C85820F7B72D0926FC9b05b43E359b7ee`
- ezETH: Renzo RestakeManager `0x74a09653A083691711cF8215a6ab074BB4e99ef5` `calculateTVLs()` total TVL (ETH) / ezETH
  `totalSupply()` (`0xbf5495Efe5DB9ce00f80364C8B423567e58d2110`)
- rsETH: Kelp LRTOracle `0x349A73444b1a310BAe67ef67973022020d70020d` `rsETHPrice()`
- pufETH `convertToAssets(1e18)` on `0xD9A442856C234a39a81a089C06451EBAa4306a72`
- rswETH `getRate()` on `0xFAe103DC9cf190eD75350761e95403b7b8aFa6c0`

LRTs are exchange-rate accruing, so the peg measure is market ratio / canonical redemption rate.
If an `eth_call` fails, that token still reports its market ratio and the peg flag becomes `unknown`.

### `/v1/restaking-risk-brief`
`regime`: `lrt_pegs_stable` (no LRT beyond ±20 bps), `lrt_peg_dislocation` (beyond ±20 bps, fewer than two discounts),
`lrt_discount_stress` (two or more LRTs discounted more than 20 bps vs canonical rate). `concentration_risk` per layer:
`elevated` if HHI >= 2500 or leader share >= 60%, `moderate` if HHI >= 1500 or leader share >= 45%, else `low`.

## Upstream sources (public, unauthenticated, no keys)

- DefiLlama protocols: `https://api.llama.fi/protocols`
- DefiLlama coins: `https://coins.llama.fi/prices/current/...`
- Ethereum JSON-RPC: `https://ethereum-rpc.publicnode.com`, fallback `https://cloudflare-eth.com`
- DefiLlama yields: `https://yields.llama.fi/pools`
- Coinbase: `https://api.coinbase.com/v2/prices/ETH-USD/spot` (ETH/USD fallback)

## Data notes

- Upstreams are fetched concurrently (`asyncio.gather`) with a 12 s timeout. Each source has a 90 s in-memory cache and
  serves its last value if a refresh fails; `stale_cache` / `stale_sources` flag this.
- `sources_ok` and `upstream_errors` report fallbacks and per-call RPC errors.
- `/v1/lrt-pegs-yields` returns 502 if LRT prices are unavailable; `/v1/restaking-tvl-share` returns 502 if protocol TVL is
  unavailable; the brief degrades gracefully with partial data.
- Prices are DefiLlama aggregated prices, not executable quotes. Informational only; not financial or trading advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://restaking-lrt-intel.onrender.com.

## Render

Root directory restaking-lrt-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public APIs + fallback simulations
    python smoke_local.py http://127.0.0.1:8421
