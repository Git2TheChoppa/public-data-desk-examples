# Base Ecosystem TVL, Stablecoin Flows & x402 Agent Economy Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://base-ecosystem-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index (routes, pricing, data sources) |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/base-tvl-protocols` | $0.01 (10000 atomic USDC) | Base chain TVL, global TVL rank and share of all DeFi TVL; top Base DeFi protocols by Base TVL with category, 1d/7d change and share; HHI + top-3 share concentration; category breakdown; live Base block height and gas (gwei, ERC-20 transfer cost in USD) |
| `GET /v1/base-yields-stablecoins` | $0.01 (10000 atomic USDC) | Base stablecoin supply breakdown (USDC, USDbC, DAI, EURC, USDT, USDe, ...), total, 1d/7d/30d change, net flows, USDC dominance; top Base yield pools (TVL >= $1M) by TVL and top stablecoin pools by APY; per-project rollup |
| `GET /v1/base-ecosystem-brief` | $0.02 (20000 atomic USDC) | Structured agent brief: Base TVL rank & top protocols, stablecoin supply & capital-flow signal, top yields, live Base gas, PayAI x402 Bazaar indexed resource count, and a concise `agent_brief` paragraph |

All paid routes work with **zero query parameters**.

### `/v1/base-tvl-protocols`
- `base_chain`: `base_tvl_usd`, `global_tvl_rank`, `chains_ranked`, `share_of_all_defi_tvl_pct`, neighbouring chains, top-5 chains (DefiLlama `/v2/chains`).
- `base_defi`: `top_protocols[]` (top 15 by `chainTvls.Base`), `concentration` (HHI = sum of squared share %, top-3 share, leader), TVL-weighted 1d/7d change, `category_breakdown`, `non_defi_context`.
  CEX, Bridge, Canonical Bridge and Chain categories are excluded from the DeFi ranking (listed as context). Risk curators and
  on-chain capital allocators are flagged `overlaps_underlying` because their deposits sit in underlying lending markets (e.g. Morpho).
  DefiLlama `change_1d`/`change_7d` are protocol-wide across all chains and are used as a momentum proxy.
- `base_network`: `block_number`, `gas_price_gwei`, `erc20_transfer_cost_eth/usd` (65,000 gas, L2 execution only), `rpc` used.

### `/v1/base-yields-stablecoins`
- `base_stablecoins`: per-asset Base circulating supply from DefiLlama stablecoins (`chainCirculating.Base`), non-USD pegs converted
  with DefiLlama prices; `featured` covers USDC, USDbC, DAI, EURC, USDT, USDe (assets DefiLlama does not track on Base report 0 with a note).
- `base_yields`: Base pools with TVL >= $1M; `top_pools_by_tvl`, `top_stablecoin_pools_by_apy` (0 < APY < 100), TVL-weighted stablecoin APY, `projects`.

### `/v1/base-ecosystem-brief`
`capital_flows.signal`: `inflows` if 7d Base stablecoin supply change > +1%, `outflows` if < -1%, else `flat`.
`x402_agent_economy.payai_bazaar_indexed_resources` = `pagination.total` from `discovery/resources?limit=1` (no full scan).

## Upstream sources (public, unauthenticated, no keys, no CoinGecko)

- DefiLlama chains: `https://api.llama.fi/v2/chains`
- DefiLlama protocols: `https://api.llama.fi/protocols`
- DefiLlama stablecoins: `https://stablecoins.llama.fi/stablecoins?includePrices=true`
- DefiLlama yields: `https://yields.llama.fi/pools`
- Base JSON-RPC: `https://mainnet.base.org`, fallback `https://base-rpc.publicnode.com`
- ETH/USD: `https://coins.llama.fi/prices/current/coingecko:ethereum`, fallback `https://api.coinbase.com/v2/prices/ETH-USD/spot`
- PayAI Bazaar: `https://facilitator.payai.network/discovery/resources?limit=1`

## Data notes

- Upstreams are fetched concurrently (`asyncio.gather`) with a 12 s timeout. Each source has a 90 s in-memory cache
  (gas 30 s, Bazaar 120 s) and serves its last value if a refresh fails; `stale_cache` / `stale_sources` flag this.
- `sources_ok` and `upstream_errors` report fallbacks and per-source errors.
- `/v1/base-tvl-protocols` returns 502 if both chains and protocols are unavailable; `/v1/base-yields-stablecoins` returns 502 if
  both stablecoins and yields are unavailable; the brief degrades gracefully with partial data.
- Informational only; not financial or trading advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://base-ecosystem-intel.onrender.com.

## Render

Root directory base-ecosystem-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public APIs + fallback simulations
    python smoke_local.py http://127.0.0.1:8421
