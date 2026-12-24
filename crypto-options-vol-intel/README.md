# Crypto Options Volatility & Futures Basis Intel (x402, Base USDC)

Pay-per-call x402 v2 API for AI agents. Payments settle in USDC on Base (eip155:8453) to
0xe079A87621f74467A4b3B8411cEe3a1C536245da via the PayAI facilitator (https://facilitator.payai.network).

## Endpoints

| Endpoint | Price | Description |
|---|---|---|
| GET / | free | Service overview |
| GET /health | free | Health + payment config |
| GET /.well-known/x402 | free | x402 discovery catalog (bazaar extensions) |
| GET /openapi.json | free | OpenAPI schema |
| GET /v1/iv-surface | $0.01 USDC | Deribit DVOL (with 24h/7d change and range), spot index price, ATM IV term structure across expiries, 25-delta call/put IV and put-minus-call skew, 25-delta butterfly, 10% OTM put-vs-call skew, per-expiry call/put OI. Query: currency=BTC\|ETH (default BTC) |
| GET /v1/futures-basis | $0.01 USDC | Deribit dated futures: exact days-to-expiry, mark, raw basis % vs index, annualized basis APR %, OI USD, 24h volume; perpetual mark/basis/funding; front-month basis, calendar spreads, contango/backwardation curve shape. Query: currency=BTC\|ETH |
| GET /v1/options-flow-summary | $0.02 USDC | Call vs put open interest and 24h volume, put/call OI and volume ratios, per-expiry breakdown with max pain, top OI strikes (gamma magnets), DVOL, IV term-structure shape, front-month futures basis, combined BTC+ETH view and per-currency comparison. Query: currency=BTC\|ETH |

Unsupported currency returns HTTP 400. Paid routes answer HTTP 402 with a base64 PAYMENT-REQUIRED header (x402 v2,
exact scheme, with the bazaar discovery extension and output schema). Retry with a signed PAYMENT-SIGNATURE header.

## Data sources (Deribit public, unauthenticated)

- https://www.deribit.com/api/v2/public/get_volatility_index_data?currency=BTC (DVOL, hourly, last 8 days)
- https://www.deribit.com/api/v2/public/get_index_price?index_name=btc_usd
- https://www.deribit.com/api/v2/public/get_book_summary_by_currency?currency=BTC&kind=option
- https://www.deribit.com/api/v2/public/get_book_summary_by_currency?currency=BTC&kind=future
- https://www.deribit.com/api/v2/public/get_instruments?currency=BTC&kind=option and kind=future (expiries, strikes)

## Data notes

- ATM IV: mark IV averaged over call and put at the strike nearest the expiry forward (underlying_price).
- Delta: Black forward delta computed from mark IV, forward and time to expiry (book summaries carry no greeks).
  25-delta IVs are linearly interpolated in delta.
- skew_25d_put_minus_call = put 25d IV - call 25d IV (positive = puts richer = downside hedging demand).
- basis_pct = (future mark / index - 1) * 100; annualized_basis_apr_pct = basis_pct * 365 / days_to_expiry.
  Very short-dated contracts (< 2 days) have noisy annualized figures.
- Max pain: strike minimizing total intrinsic value paid to option holders at expiry, weighted by open interest.
- Informational market data only; not financial advice.
- Caching: Deribit market snapshot per currency cached in memory for 60 s.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else the request base URL.

## Render

Root directory crypto-options-vol-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live Deribit API (BTC and ETH)
    python smoke_local.py http://127.0.0.1:8410
