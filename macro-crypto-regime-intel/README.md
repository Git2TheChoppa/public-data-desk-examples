# Macro Treasury Yields & Crypto Regime Intel (x402, Base USDC)

Pay-per-call x402 v2 API for AI agents. Payments settle in USDC on Base (eip155:8453) to
0xe079A87621f74467A4b3B8411cEe3a1C536245da via the PayAI facilitator (https://facilitator.payai.network).

## Endpoints

| Endpoint | Price | Description |
|---|---|---|
| GET / | free | Service overview |
| GET /health | free | Health + payment config |
| GET /.well-known/x402 | free | x402 discovery catalog (bazaar extensions) |
| GET /openapi.json | free | OpenAPI schema |
| GET /v1/treasury-yield-curve | $0.01 USDC | US Treasury daily par yield curve (1M-30Y) with latest record date and 1d/1w/1m/1y changes (bp), 10Y-2Y / 10Y-3M / 30Y-5Y slopes, 2s5s10s butterfly, inversion flags and curve shape, 10Y percentile vs trailing year, TIPS real yields and breakeven inflation, Fiscal Data average interest rates on bills, notes, bonds, TIPS and FRNs with MoM/YoY changes, total public debt (debt to the penny), 0-100 yield-pressure score. No query parameters |
| GET /v1/crypto-spot-breadth | $0.01 USDC | Live breadth across 19 majors (BTC, ETH, SOL, XRP, DOGE, LINK, AAVE, SUI, AVAX, BNB, ADA, LTC, DOT, HYPE, TRX, UNI, NEAR, APT, BCH): price, 24h % change, advancing vs declining %, advance/decline ratio, mean/median return, dispersion, BTC vs alts leadership, top gainers/losers, spot and Hyperliquid perp volume leaders, 0-100 breadth score, Hyperliquid funding/OI posture. No query parameters |
| GET /v1/macro-regime-snapshot | $0.02 USDC | Treasury curve + yield pressure combined with crypto breadth and Hyperliquid funding/OI posture into a risk-on / neutral / risk-off classification with 0-100 regime score, confidence, component scores, key drivers and agent summary. No query parameters |

Paid routes answer HTTP 402 with a base64 PAYMENT-REQUIRED header (x402 v2, exact scheme, with the bazaar discovery
extension and output schema). Retry with a signed PAYMENT-SIGNATURE header.

## Data sources (public, unauthenticated)

- https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{YYYY}/all?type=daily_treasury_yield_curve (daily par yield curve; current + prior year for 1y lookback)
- https://home.treasury.gov/resource-center/data-chart-center/interest-rates/daily-treasury-rates.csv/{YYYY}/all?type=daily_treasury_real_yield_curve (TIPS real yields)
- https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/avg_interest_rates (monthly average interest rates on Treasury securities)
- https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v2/accounting/od/debt_to_penny (total public debt)
- https://api.kraken.com/0/public/Ticker (spot prices, 24h volume)
- https://api.exchange.coinbase.com/products/{ASSET}-USD/stats (rolling 24h open/last)
- https://api.hyperliquid.xyz/info POST {"type":"metaAndAssetCtxs"} (perp mark, prevDayPx, funding, open interest)

## Data notes

- 24h change: Coinbase Exchange rolling 24h open vs last; fallback Hyperliquid perp mark vs prevDayPx, then Kraken
  last vs UTC-day open. Each asset reports its change_source.
- Yield-pressure score 0-100 (low < 35, moderate < 65, high >= 65): 10Y percentile in trailing year, 1-month 10Y change,
  10Y TIPS real yield, 3M-10Y inversion.
- Breadth score 0-100: % advancing and median 24h return.
- Regime score = 50% breadth + 30% (100 - yield pressure) + 20% perp positioning (weights renormalized if a component
  is unavailable); >= 60 risk_on, <= 40 risk_off, otherwise neutral.
- Upstream failures degrade gracefully: failed sources are listed in upstream_errors and the response still returns.
  HTTP 502 only if every source for a route fails.
- Caching: crypto upstream responses 50 s, Treasury data 15 min (it changes at most daily). Upstream timeout 15 s with one retry.
- Informational only; not financial advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://macro-crypto-regime-intel.onrender.com.

## Render

Root directory macro-crypto-regime-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live Treasury + exchange APIs
    python smoke_local.py http://127.0.0.1:8412
