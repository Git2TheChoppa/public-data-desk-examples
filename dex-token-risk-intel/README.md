# DEX Token Liquidity & Rug-Risk Scanner (x402, Base USDC)

Pay-per-call x402 v2 API for AI agents. Payments settle in USDC on Base (eip155:8453) to
0xe079A87621f74467A4b3B8411cEe3a1C536245da via the PayAI facilitator (https://facilitator.payai.network).

## Endpoints

| Endpoint | Price | Description |
|---|---|---|
| GET / | free | Service overview |
| GET /health | free | Health + payment config |
| GET /.well-known/x402 | free | x402 discovery catalog (bazaar extensions) |
| GET /openapi.json | free | OpenAPI schema |
| GET /v1/token-security | $0.01 USDC | GoPlus contract security flags (honeypot, cannot sell all, buy/sell/transfer tax, open source, proxy, mintable, owner/renounced, hidden owner, owner can change balances, pausable, blacklist, modifiable tax), holder concentration, LP locked/burned share, computed 0-100 risk score + level + summary, DexScreener liquidity context. Query: chain (default base), address (default Base WETH 0x4200000000000000000000000000000000000006) |
| GET /v1/trending-boosts | $0.01 USDC | DexScreener top + latest boosted tokens merged/ranked, enriched with price, liquidity, 24h volume, price change, 24h buys/sells, FDV, market cap, pair age, DEX venue and quick warnings. Query: chain (optional filter), limit (default 15, max 30) |
| GET /v1/pair-due-diligence | $0.02 USDC | DexScreener top pairs (TVL, 24h volume, buys/sells, FDV, market cap, pair age, DEX venues, FDV/liquidity) + GoPlus security flags, combined into contract and liquidity risk scores and a composite rug-risk verdict with key reasons. Query: chain (default base), address (default Base AERO 0x940181a94a35a4569e4529a3cdfb74e38fd98631) |

Chains: base (8453), ethereum (1), bsc (56), arbitrum (42161), polygon (137), optimism (10), avalanche (43114),
solana. Other DexScreener chain IDs are accepted; GoPlus is then reported as unavailable and the report uses
DexScreener liquidity data only. A pair address passed as `address` is resolved to its base token.
Invalid chain/address or unknown token returns HTTP 400. Paid routes answer HTTP 402 with a base64 PAYMENT-REQUIRED
header (x402 v2, exact scheme, with the bazaar discovery extension and output schema). Retry with a signed
PAYMENT-SIGNATURE header.

## Data sources (public, unauthenticated)

- https://api.dexscreener.com/token-boosts/top/v1 and /token-boosts/latest/v1
- https://api.dexscreener.com/tokens/v1/{chainId}/{addresses} (batch enrichment)
- https://api.dexscreener.com/token-pairs/v1/{chainId}/{tokenAddress}
- https://api.dexscreener.com/latest/dex/pairs/{chainId}/{pairAddress} (pair -> token resolution)
- https://api.gopluslabs.io/api/v1/token_security/{chain_id}?contract_addresses={address}
- https://api.gopluslabs.io/api/v1/solana/token_security?contract_addresses={address}

## Data notes

- Risk score 0-100 (low < 25, moderate < 50, high < 75, critical >= 75) is a weighted heuristic over GoPlus flags.
  GoPlus trust-list tokens are capped at 20 unless flagged as honeypots. Top holder = largest of the top-10 holders
  that is not locked or burned; large contract holders (e.g. lockers/escrows) still count, so check top_holders tags.
- Due diligence composite = 60% contract risk + 40% liquidity risk (thin/new liquidity, FDV vs liquidity, no sells,
  price crash); if contract data is unavailable, composite = liquidity risk + 10.
- If GoPlus rate-limits, errors, or has no record, responses still return HTTP 200 with goplus.available=false and a note.
- Boosts are paid DexScreener promotions, not endorsements.
- Caching: upstream responses cached in memory for 45 s. Upstream timeout 15 s with one retry.
- Informational only; not financial advice or a guarantee of safety.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://dex-token-risk-intel.onrender.com.

## Render

Root directory dex-token-risk-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live DexScreener + GoPlus APIs
    python smoke_local.py http://127.0.0.1:8411
