# DeFi Perp DEX Volume, Open Interest & Funding Arbitrage Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://perp-dex-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service landing JSON: routes, pricing, data sources |
| `GET /health` | free | Health check |
| `GET /.well-known/x402` | free | x402 discovery catalog with PayAI Bazaar extensions |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/perp-dex-leaders` | $0.01 (10000 atomic USDC) | Top on-chain perp DEXs by 24h/7d/30d volume, market share %, 1d/7d momentum %, open interest, HHI concentration |
| `GET /v1/hl-dydx-funding-arb` | $0.01 (10000 atomic USDC) | Hyperliquid vs dYdX v4 funding (annualized), OI, prices, 24h volume; funding spreads, long/short legs, cross-DEX arbs and cash-and-carry plays |
| `GET /v1/perp-dex-brief` | $0.02 (20000 atomic USDC) | Structured agent brief: volume leaders + concentration, top cross-DEX funding arbs, top cash-and-carry plays, regime, `agent_brief` |

All paid routes work with **zero query parameters**.

## Data sources (free, no API keys, JSON only)

- DefiLlama derivatives volume: `https://api.llama.fi/overview/derivatives?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true`
  — tried first. As of 2026-12 the free DefiLlama host answers HTTP 402 ("only available on the DefiLlama Pro API"),
  so the service falls back to CoinGecko and reports the 402 in `upstream_errors`. If DefiLlama reopens the endpoint it is used automatically.
- CoinGecko derivatives exchanges: `https://api.coingecko.com/api/v3/derivatives/exchanges?per_page=250` (24h volume and OI in BTC),
  filtered to a curated list of on-chain perp DEXs.
- CoinGecko volume chart: `https://api.coingecko.com/api/v3/exchanges/{id}/volume_chart?days=30` (daily volume in BTC) for 7d/30d volume and momentum.
- DefiLlama open interest: `https://api.llama.fi/overview/open-interest?excludeTotalDataChart=true&excludeTotalDataChartBreakdown=true` (OI fallback).
- BTC/USD: Coinbase `https://api.coinbase.com/v2/prices/BTC-USD/spot` (fallback CoinGecko simple price).
- Hyperliquid: `POST https://api.hyperliquid.xyz/info` body `{"type":"metaAndAssetCtxs"}`.
- dYdX v4 indexer: `https://indexer.dydx.trade/v4/perpetualMarkets`.

## Data notes

- `volume_basis` says which source produced the leaderboard (`defillama_derivatives_volume` or `coingecko_derivatives_exchanges_fallback`).
- CoinGecko BTC-denominated volumes are converted at spot BTC/USD. 7d/30d volumes sum daily chart points; 1d momentum compares the
  last two completed UTC days; 7d momentum compares the last 7 completed days with the prior 7. Volume charts are cached 30 min.
- HHI = sum of squared 24h market-share percentages (0-10000): <1500 unconcentrated, 1500-2500 moderate, >2500 highly concentrated.
- Funding is hourly on both Hyperliquid and dYdX v4; annualized = hourly rate x 24 x 365. Spread = Hyperliquid minus dYdX annualized funding.
  `long_venue` is the venue with the lower funding rate, `short_venue` the higher one. Net APR is gross of fees, slippage and borrow.
- Liquidity filter for ranked arbs: open interest >= $1M and 24h volume >= $250k on each leg.
- Cash-and-carry: positive funding -> short perp / long spot; negative funding -> long perp / short spot.
- Upstreams are fetched concurrently (`asyncio.gather`) with a 10 s timeout. Each source has a 60 s in-memory cache and serves its
  last value if a refresh fails; `stale_cache` / `stale_sources` flag this. `sources_ok` and `upstream_errors` report fallbacks.
- If dYdX is unavailable, Hyperliquid cash-and-carry is still served (and vice versa). Leaders return 502 only if no volume source is
  available and nothing is cached; the brief degrades gracefully with partial data.
- Informational only; not financial or trading advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://perp-dex-intel.onrender.com.

## Render

Root directory perp-dex-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public APIs + fallback simulations
    python smoke_local.py http://127.0.0.1:8421
