# Prediction Market Cross-Venue Odds & Arb Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://prediction-odds-arb-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/cross-venue-arb` | $0.01 (10000 atomic USDC) | Polymarket vs Kalshi matched markets, probability spreads, gross arb edge |
| `GET /v1/high-conviction-movers` | $0.01 (10000 atomic USDC) | High-volume, high-conviction and biggest-moving markets on both venues |
| `GET /v1/event-consensus-brief` | $0.02 (20000 atomic USDC) | Cross-venue consensus, disagreement alerts, venue totals, agent brief |

All paid routes work with **zero query parameters**.

### `/v1/cross-venue-arb`
Optional: `min_spread_bps` (default 0), `limit` (default 20, 1-100). Matches live Polymarket and Kalshi markets with
IDF-weighted token similarity (with team nickname/city aliasing for US sports, year, numeric-threshold, outcome-label and
category checks). Each pair reports both markets (probability, bid/ask, spread, 24h change, 24h volume, liquidity or open
interest, category, end time, link), the probability spread in percentage points and bps, the executable gross arb edge
from asks/bids and its direction, and combined 24h volume. `top_unmatched_high_volume` lists the highest-volume markets
on each venue that had no cross-venue match. Pairs are sorted by gross arb edge.

### `/v1/high-conviction-movers`
Optional: `venue` (`all` default, `polymarket`, `kalshi`), `limit` (default 25, 1-100). Returns
`top_by_volume_24h`, `high_conviction` (probability >= 80% or <= 20%, ranked by volume x conviction),
`biggest_24h_movers` (24h volume >= 1000), `tightest_spread_liquid` (spread <= 1 cent, probability 5-95%), signal tags
per market, and a category breakdown.

### `/v1/event-consensus-brief`
Optional: `topic` (`macro`, `politics`, `elections`, `geopolitics`, `crypto`, `sports`, `tech`/`ai`,
`entertainment`, `weather`) and/or `query` (keyword). Omitted = market-wide brief. Returns venue totals, category
breakdown, volume-weighted cross-venue consensus probabilities for matched markets, venue disagreement alerts (>= 5pp),
top markets per venue and a structured `agent_brief`.

## Upstream sources (public, unauthenticated)

- https://gamma-api.polymarket.com/markets?active=true&closed=false&limit=100&order=volume24hr&ascending=false (top 1200 by 24h volume)
- https://api.elections.kalshi.com/trade-api/v2/events?status=open&limit=200&with_nested_markets=true (all pages)

Kalshi's `/markets?status=open` listing is dominated by multivariate combo (MVE) markets and omits some large series
(e.g. the 2028 presidential nomination markets), so open events with nested markets are used. Kalshi price fields are the
`*_dollars` strings (`yes_bid_dollars`, `yes_ask_dollars`, `last_price_dollars`, `previous_price_dollars`); volume and
open interest are `volume_24h_fp`, `volume_fp`, `open_interest_fp`.

## Data notes

- Probabilities are implied probabilities of the listed outcome: mid of bid/ask when the book is no wider than 20 cents,
  otherwise Polymarket outcome price / Kalshi last price. For Polymarket team-vs-team markets this is the first outcome.
- Kalshi 24h change = last price - previous price; Polymarket 24h change = `oneDayPriceChange`.
- Kalshi volume is in contracts; Polymarket volume is in USD.
- Matching and arb edges are heuristic and gross of fees, slippage and resolution-rule differences; verify both markets
  resolve identically before acting.
- Upstream failures degrade gracefully: failed sources are listed in `upstream_errors` (stale cache is served if
  available). HTTP 502 only if a route has no usable data. Unknown `venue` returns HTTP 400.
- Caching: both venues 60 s, match results 60 s. Upstream timeout 25 s with retries (429/5xx backoff).
- Informational only; not financial advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://prediction-odds-arb-intel.onrender.com.

## Render

Root directory prediction-odds-arb-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live Polymarket Gamma + Kalshi APIs
    python smoke_local.py http://127.0.0.1:8414
