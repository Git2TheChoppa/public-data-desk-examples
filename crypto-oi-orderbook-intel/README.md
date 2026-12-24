# Crypto Open Interest & Orderbook Imbalance Intel (x402, Base USDC)

Pay-per-call x402 v2 API for AI agents. Payments settle in USDC on Base (eip155:8453) to
0xe079A87621f74467A4b3B8411cEe3a1C536245da via the PayAI facilitator (https://facilitator.payai.network).

## Endpoints

| Endpoint | Price | Description |
|---|---|---|
| GET / | free | Service overview |
| GET /health | free | Health + payment config |
| GET /.well-known/x402 | free | x402 discovery catalog (bazaar extensions) |
| GET /openapi.json | free | OpenAPI schema |
| GET /v1/oi-leaderboard | $0.01 USDC | Cross-venue perpetual open interest (USD), 24h volume (USD), OI/volume ratio, mark/index basis (bps) and funding across Hyperliquid, dYdX v4, Gate, Bitget, KuCoin; ranked by total OI. Query: symbols=BTC,ETH, limit=25 |
| GET /v1/orderbook-imbalance | $0.01 USDC | L2 bid/ask depth (USD) within 0.1%, 0.5%, 1.0% of mid, imbalance (bid-ask)/(bid+ask), spread (bps), cross-venue mid divergence across Hyperliquid, Gate, Bitget, KuCoin. Query: symbol=BTC |
| GET /v1/market-microstructure | $0.02 USDC | Combined OI, L2 imbalance, funding, basis, and crowding/liquidity signal for one symbol. Query: symbol=BTC |

Paid routes answer HTTP 402 with a base64 PAYMENT-REQUIRED header (x402 v2, exact scheme, with the
bazaar discovery extension and output schema). Retry with a signed PAYMENT-SIGNATURE header.

## Data notes

- Open interest is one-sided USD notional: Hyperliquid OI(base)*mark; dYdX OI(base)*oracle; Gate position_size*quanto_multiplier*mark; Bitget holdingAmount*mark; KuCoin openInterest(lots)*|multiplier|*mark.
- Orderbook contract sizes are converted to base units (Gate quanto_multiplier, KuCoin multiplier).
- Top-of-book and spreads come from fine books. Where a fine book does not reach 1.3% from mid (common for BTC), deeper aggregated books are appended only beyond the fine book's reach: Hyperliquid nSigFigs 4/3, Gate interval grouping (1/5 x 10^k), Bitget merge-depth scale1-3. KuCoin uses the full snapshot. Each venue reports `book_covers_band`.
- Caching: open interest 60 s, orderbooks 30 s per symbol (in memory).
- Crowding/liquidity signal is a transparent heuristic (see `signal.method`); not financial advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else the request base URL.

## Render

Root directory crypto-oi-orderbook-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live upstreams (BTC, ETH)
    python smoke_local.py http://127.0.0.1:8407
