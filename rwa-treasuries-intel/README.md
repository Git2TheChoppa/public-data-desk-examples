# Tokenized RWAs, On-Chain T-Bills & Gold Peg Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://rwa-treasuries-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index (routes, pricing, data sources) |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/rwa-tvl-leaders` | $0.01 (10000 atomic USDC) | Top tokenized RWA platforms by active AUM (Securitize/BlackRock BUIDL, Spiko, Franklin Templeton BENJI, Ondo, Tether Gold, Paxos Gold, Circle USYC/Hashnote, Maple, Superstate, Centrifuge, ...) with 1d/7d/30d change, chain breakdown, category and market share, total RWA AUM, 7d inflow/outflow leaders; plus DefiLlama category-RWA DeFi protocols by TVL with 1d/7d growth, chains and category share |
| `GET /v1/tokenized-gold-tbills` | $0.01 (10000 atomic USDC) | PAXG vs XAUT prices, spread in USD and bps, arb-watch flag (>25 bps); USDY and OUSG prices; tokenized T-bill / RWA yields (Ondo USDY/OUSG, BUIDL, Superstate USTB, Circle USYC, Spiko USTBL, OpenEden TBILL, MatrixDock STBT, Usual, Maple, Sky sUSDS, ...) vs off-chain 3M (DGS3MO) and 10Y (DGS10) US Treasury benchmark; T-bill vs 3M spread in bps |
| `GET /v1/rwa-allocation-brief` | $0.02 (20000 atomic USDC) | Structured agent brief: RWA AUM inflows/leaders, tokenized T-bill vs 3M Treasury spread, DeFi stablecoin vs T-bill yield comparison, PAXG vs XAUT gold-peg arb watch, allocation signal, agent_brief paragraph |

All paid routes work with **zero query parameters**.

### `/v1/rwa-tvl-leaders`
- `tokenized_rwa_platforms`: from the public DefiLlama RWA dashboard (`https://defillama.com/rwa`). DefiLlama lists most
  tokenized funds/issuers (Ondo Yield Assets, BlackRock BUIDL, Paxos Gold, Tether Gold, Centrifuge, Maple RWA, ...) under
  category `RWA` in `api.llama.fi/protocols` **without** TVL, so platform-level AUM comes from the dashboard's per-asset
  active AUM, with 1d/7d/1m priors for growth. Includes `leaders` (top 20 platforms), `category_breakdown`,
  `chain_breakdown`, `featured_assets` (BUIDL, BENJI, USTB, USYC, USDY, OUSG, PAXG, XAUT), `top_7d_inflows` /
  `top_7d_outflows`.
- `defi_rwa_protocols`: `api.llama.fi/protocols` filtered to category `RWA` with TVL > 0 (Huma, Ethena USDtb, Re,
  RealT, Usual USD0, Sky RWA, ...), with TVL, 1d/7d change, chain breakdown and category share.

### `/v1/tokenized-gold-tbills`
- `gold`: PAXG `0x45804880De22913dAFE09f4980848ECE6EcbAf78` and XAUT `0x68749665FF8D2d112Fa859AA293F07A622782F38`
  (Ethereum) from DefiLlama coins; `spread_bps_paxg_vs_xaut = (PAXG / XAUT - 1) * 10000`; `arb_watch` when the absolute
  spread exceeds 25 bps.
- `tbill_tokens`: USDY `0x96F6eF951840721AdBF46Ac996b59E0235CB985C`, OUSG `0x1B19C19393e2d034D8Ff31ff34c81252FcBbee92`.
- `rwa_yields`: DefiLlama yields pools grouped per product (TVL-weighted APY across chains, 30d mean, TVL, chains, bucket
  `tbill` / `credit` / `defi_stable`), each with spread vs 3M and 10Y Treasury in bps.
- `treasury_benchmark`: FRED DGS3MO / DGS10; if FRED fails, the U.S. Treasury daily par yield curve CSV (3 Mo / 10 Yr).
- `yield_comparison`: TVL-weighted tokenized T-bill APY vs 3M/10Y UST (bps), DeFi stablecoin (sUSDS, sUSDe, sfrxUSD)
  TVL-weighted APY vs tokenized T-bills and vs 3M UST, best tokenized T-bill yield.

### `/v1/rwa-allocation-brief`
`allocation_signal` (`gold_peg_arb_watch`, `defi_stable_yield_premium` (>100 bps), `tokenized_tbill_premium`
(>25 bps vs 3M), `neutral`), `rwa_flow_trend_7d`, leaders, flows, yields, gold peg and `agent_brief`.

## Upstream sources (public, unauthenticated, no keys)

- DefiLlama RWA dashboard: `https://defillama.com/rwa`
- DefiLlama protocols: `https://api.llama.fi/protocols`
- DefiLlama coins: `https://coins.llama.fi/prices/current/...`
- DefiLlama yields: `https://yields.llama.fi/pools`
- FRED: `https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS3MO`, `...?id=DGS10`
- U.S. Treasury (fallback): `https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv`

## Data notes

- Upstreams are fetched concurrently (`asyncio.gather`) with a 15 s timeout. Each source has its own in-memory cache
  (90 s; dashboard, protocols, yields and Treasury 120 s) and serves its last value if a refresh fails; `stale_cache` /
  `stale_sources` flag this.
- `sources_ok` and `upstream_errors` report failures and fallbacks (for example the Treasury.gov fallback).
- `/v1/rwa-tvl-leaders` returns 502 if both the RWA dashboard and /protocols are unavailable; `/v1/tokenized-gold-tbills`
  returns 502 if both prices and yields are unavailable; the brief degrades gracefully with partial data.
- Prices are DefiLlama aggregated prices, not executable quotes. Informational only; not financial or trading advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://rwa-treasuries-intel.onrender.com.

## Render

Root directory rwa-treasuries-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public APIs + fallback simulations
    python smoke_local.py http://127.0.0.1:8421
