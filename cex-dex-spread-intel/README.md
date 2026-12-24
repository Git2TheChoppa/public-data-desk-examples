# Crypto Spot CEX vs DEX Spread & Arbitrage Scanner

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://cex-dex-spread-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/cex-dex-spreads` | $0.01 (10000 atomic USDC) | CEX median / best bid / best ask vs top-liquidity DEX price, dislocation bps, direction, net-of-fee arb signal |
| `GET /v1/cross-cex-arb` | $0.01 (10000 atomic USDC) | Cross-exchange bid/ask spreads, buy-low / sell-high venues, executable spread bps |
| `GET /v1/execution-venue-brief` | $0.02 (20000 atomic USDC) | Best venue to buy and sell (CEX vs DEX), dislocations, structured agent brief |

All paid routes work with **zero query parameters**.

Tracked tokens (15): ETH (WETH), BTC (WBTC), SOL, LINK, UNI, AAVE, ARB, OP, LDO, CRV, SKY (ex-MKR), PENDLE, AERO (Base), SUI, AVAX.
Aliases accepted: `WETH`, `WBTC`, `XBT`, `WAVAX`, `MKR` -> `SKY`, and pair forms like `ETH-USD`, `SOL/USDT`.

### `/v1/cex-dex-spreads`
Optional: `symbol`, `min_spread_bps` (minimum absolute dislocation), `limit` (1-100, default 20).
Returns `spreads` ranked by `abs_dislocation_bps`: `cex_median_mid`, `cex_best_bid` / `cex_best_bid_venue`,
`cex_best_ask` / `cex_best_ask_venue`, `cex_per_venue` (bid, ask, mid, quote, spread), `dex` (price, source, chain, dex,
pair, liquidity, 24h volume), `dislocation_bps` = (DEX / CEX median - 1) * 1e4, `direction` (`dex_premium` / `cex_premium` / `flat`),
and `arb` (buy/sell legs, gross executable bps, net-of-fees bps, `signal` = `actionable` / `watch` / `none`).

### `/v1/cross-cex-arb`
Optional: `symbol`, `min_spread_bps` (minimum gross mid spread), `limit` (1-100, default 20).
Returns `opportunities` ranked by `executable_spread_bps`: highest/lowest mid venues, `buy_low_venue` + `buy_ask`,
`sell_high_venue` + `sell_bid`, `gross_mid_spread_bps`, `executable_spread_bps` (sell bid / buy ask - 1 across different venues),
`net_of_fees_bps`, `signal`, and `per_venue` quotes.

### `/v1/execution-venue-brief`
Optional: `symbol` (omitted = market-wide brief across all tracked tokens). Returns per token `best_buy` and `best_sell`
(lowest ask / highest bid across CEXs vs the DEX pool price), fee-adjusted variants, CEX-DEX dislocation and arb, cross-CEX
opportunity; plus `largest_cex_dex_dislocations`, `actionable_symbols`, `venue_preference` and `agent_brief`.

Unknown `symbol` or out-of-range `limit` returns HTTP 400 (after payment).

## Upstream sources (public, unauthenticated, no keys)

- Coinbase Exchange: `https://api.exchange.coinbase.com/products/{PAIR}/ticker` (USD pairs, plus `USDT-USD`)
- Kraken: `https://api.kraken.com/0/public/Ticker?pair=...` (USD pairs, plus `USDTUSD`)
- OKX: `https://www.okx.com/api/v5/market/tickers?instType=SPOT` (USDT pairs converted to USD via USDT-USD; USDC fallback)
- Bitstamp: `https://www.bitstamp.net/api/v2/ticker/` (all tickers)
- Gemini: `https://api.gemini.com/v1/pubticker/{sym}usd`
- DexScreener: `https://api.dexscreener.com/tokens/v1/{chain}/{addresses}` (top pair per token, grouped by chain: ethereum, arbitrum, optimism, base, solana, sui, avalanche)
- DeFiLlama coins: `https://coins.llama.fi/prices/current/{chain:address,...}` (DEX price fallback)

Bybit is not used: it returns HTTP 403 geo-blocks for US IPs.

## Data notes

- Snapshot cached 25 s; stale cache is served if a refresh fails. Per-venue failures are listed in `upstream_errors`;
  HTTP 502 only if all CEX venues or all DEX sources fail. Timeout 7 s.
- Venue quotes with bid-ask spread > 100 bps, or mids > 150 bps from the cross-venue median (when 3+ venues), are dropped
  and listed in `excluded_venue_quotes` (e.g. stale Bitstamp/Gemini books on thin tokens).
- DexScreener prices > 25% off the CEX median are ignored in favour of DeFiLlama.
- Net-of-fee figures subtract assumed retail taker fees (bps): coinbase 60, kraken 40, gemini 40, bitstamp 30, okx 10, DEX pool 30.
  Gas, price impact, transfer/withdrawal costs and latency are not included; cross-venue arbs need pre-funded inventory.
- Informational only; not financial or trading advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://cex-dex-spread-intel.onrender.com.

## Render

Root directory cex-dex-spread-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public CEX / DEX APIs
    python smoke_local.py http://127.0.0.1:8418
