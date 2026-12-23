# PolyEdge — Live Polymarket Arbitrage, Mispricing & Mover Scanner

By **Public Data Desk**. Standalone Node.js 20+ app with **zero npm dependencies**.

PolyEdge scans the most active Polymarket events (top 800 by 24h volume) and markets (top 500) from Polymarket's public **Gamma** and **CLOB** APIs (no API key needed) and surfaces:

- **Multi-outcome (neg-risk) basket mispricing**: sum of YES best asks / best bids across every open outcome, checked against live CLOB order-book depth, minus Polymarket taker fees (`feeRate × p × (1 − p)` per share).
- **Wide bid/ask spreads** on high-volume markets.
- **24h biggest probability movers**, **24h volume leaders**, and **volume spikes** (24h volume ≥ 60% of trailing 7-day volume).

Honesty rules baked in:
- Augmented neg-risk events whose "Other" bucket is not an open market are labelled `incomplete_set_discount` (a sub-$1 basket is **not** risk-free there).
- Mid-price sums distorted by missing bids/asks, wide leg spreads, or where the executable band [Σ bid, Σ ask] still contains 1.00 are labelled `illiquid_mid_distortion`.
- Only exhaustive baskets with positive edge **after** taker fees are labelled `buy_all_yes_arb` / `sell_all_yes_arb`.

## Endpoints

| Endpoint | Access | Description |
|---|---|---|
| `GET /` | Free | Dark-mode live dashboard (auto-refresh 30s). Top 3 opportunities free; the rest gated behind Pro. |
| `GET /health` | Free | Health + upstream Polymarket status |
| `GET /v1/sample`, `GET /v1/dashboard` | Free | Live snapshot: leaders, movers, spikes, top 3 opportunities |
| `GET /v1/arbs` | Pro key or x402 $0.02 | Full opportunity list (`?limit=&kind=`) |
| `GET /v1/movers` | Pro key or x402 $0.01 | Full movers, leaders, spikes |
| `GET /v1/markets/:slug` | Pro key or x402 $0.01 | Market/event edge report with order-book depth |
| `GET /v1/pricing` | Free | Pricing & payment details |
| `POST /v1/keys/claim` | Free | `{"txSig":"...","tier":"monthly"|"quarterly"}` → verifies Solana USDC transfer on-chain → `pe_live_...` key |
| `POST /mcp` | Free + paid tools | Streamable-HTTP MCP: `get_free_polymarket_snapshot` (free), `get_live_arbs`, `get_volume_movers`, `get_market_edge` |

**PolyEdge Pro:** $19 USDC / 30 days (20,000 calls) or $49 USDC / 90 days (75,000 calls), paid in Solana USDC to `CDYwXPcDMGr3pBn7ssEJHE1xVrRyGdphVfkvMjWePuxj` (mint `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`). Send the key as `X-API-Key` or `Authorization: Bearer`.

x402 v2 pay-per-call: unpaid requests get HTTP 402 with `accepts[]` (scheme `exact`, network `solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp`) and a `PAYMENT-REQUIRED` header; payment is verified and settled through the PayAI facilitator.

## Run

```bash
npm start            # PORT (default 4030)
npm test             # live end-to-end tests against Polymarket
```

Environment: `PORT`, `PUBLIC_BASE_URL` (optional; otherwise derived from `x-forwarded-proto` + host), `PAY_TO_SOLANA`, `SOLANA_RPC_URL`, `POLYEDGE_DATA_DIR`.

## Deploy on Render (free web service)

New → Web Service → connect `Git2TheChoppa/public-data-desk-examples` → Root Directory `polyedge` → Runtime Node → Build command `npm install` (no-op) → Start command `node src/server.js` → Health check path `/health` → Plan Free. `render.yaml` is included.

Note: issued API keys are stored in a local JSON file; Render's free filesystem is ephemeral, so keys reset on redeploy/restart.

Informational only, not financial advice. Not affiliated with Polymarket.
