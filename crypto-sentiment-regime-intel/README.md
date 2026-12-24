# Crypto Fear, Dominance & Market Sentiment Regime Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://crypto-sentiment-regime-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index (routes, pricing, data sources) |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/sentiment-dominance` | $0.01 (10000 atomic USDC) | Fear & Greed (current, 7d/30d delta + trend), BTC/ETH/stablecoin dominance, total market cap + 24h momentum, stablecoin supply + DeFi TVL momentum |
| `GET /v1/sector-rotation` | $0.01 (10000 atomic USDC) | 24h/7d performance and rankings for L1, L2, DeFi, AI, Meme, RWA, Stablecoins; leader/laggard, top-bottom spread, alts vs BTC |
| `GET /v1/market-regime-brief` | $0.02 (20000 atomic USDC) | Regime (risk-on / risk-off / btc-dominance-squeeze / alt-rotation / neutral-chop), regime score, confidence, signals, positioning, agent brief |

All paid routes work with **zero query parameters**.

### `/v1/sentiment-dominance`
Returns `fear_greed` (value, classification, value/delta/trend for 7d and 30d, 7d & 30d averages, 30d min/max, last 8 daily
values), `dominance` (BTC, ETH, stablecoin = DeFiLlama USD-pegged supply / total market cap, BTC dominance state),
`market` (total market cap, 24h change, 24h volume, CoinGecko and CoinPaprika views), `stablecoins` (supply and 24h/7d/30d
changes, top 5), `defi_tvl` (TVL and 24h/7d/30d changes) and a `summary`.

### `/v1/sector-rotation`
Sector performance is the market-cap-weighted 24h/7d price change of curated liquid bellwether baskets:
L1 (BTC, ETH, SOL, BNB, TRX, ADA, AVAX, SUI, NEAR), L2 (ARB, OP, POL, STRK, MNT, IMX),
DeFi (UNI, AAVE, LDO, SKY, CRV, PENDLE, JUP, ENA), AI (TAO, RENDER, FET, VIRTUAL, ICP, NEAR),
Meme (DOGE, SHIB, PEPE, BONK, WIF, FLOKI), RWA (ONDO, LINK, PLUME, POLYX). Stablecoins = DeFiLlama USD-pegged supply change.
CoinGecko category market cap and 24h category change are attached as context. Returns `sectors` (with members, breadth,
best/worst 7d), `ranking_24h`, `ranking_7d`, `leader_7d`/`laggard_7d` (risk sectors), top-bottom spreads, `benchmarks`
(BTC and alt-sector averages, alts minus BTC) and `rotation` label.

### `/v1/market-regime-brief`
Combines the two views. `regime_score` (-100..+100) sums clamped components: Fear & Greed, total market cap 24h, BTC 7d,
DeFi TVL 7d, stablecoin supply 7d, alt sectors vs BTC 7d. Classification order: alt-rotation (alts beat BTC by >= 3 pct pts
over 7d), btc-dominance-squeeze (BTC dominance >= 55% and alts lag BTC by >= 1.5 pct pts), risk-off (score <= -20, or extreme
fear with negative score and no strong rebound), risk-on (score >= 20 and Fear & Greed >= 50), else neutral-chop.
`confidence` reflects component agreement and source coverage. If sector sources are down the brief still returns with
`sector_rotation.available = false`.

## Upstream sources (public, unauthenticated, no keys)

- Alternative.me Fear & Greed: `https://api.alternative.me/fng/?limit=31`
- CoinGecko: `https://api.coingecko.com/api/v3/global`, `/api/v3/coins/categories`, `/api/v3/coins/markets?price_change_percentage=24h,7d`
- CoinPaprika (fallbacks): `https://api.coinpaprika.com/v1/global`, `https://api.coinpaprika.com/v1/tickers`
- DeFiLlama: `https://stablecoins.llama.fi/stablecoins?includePrices=true`, `https://api.llama.fi/v2/historicalChainTvl`

## Data notes

- All upstreams are fetched concurrently (`asyncio.gather`) with a 6 s timeout; snapshot cached 90 s. Each source keeps its
  own cache and serves its last value if a refresh fails; `stale_cache` / `stale_sources` flag this.
- Per-source failures are listed in `upstream_errors`, successes in `sources_ok`. CoinGecko failures fall back to
  CoinPaprika per coin / for global stats. Cold responses finish in about 1 s.
- Informational only; not financial or trading advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://crypto-sentiment-regime-intel.onrender.com.

## Render

Root directory crypto-sentiment-regime-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public APIs + fallback simulations
    python smoke_local.py http://127.0.0.1:8421
