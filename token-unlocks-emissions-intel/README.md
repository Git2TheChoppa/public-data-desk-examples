# Crypto Token Unlocks, Emissions & Vesting Cliff Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://token-unlocks-emissions-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/upcoming-unlocks` | $0.01 (10000 atomic USDC) | Upcoming 7/30/90d token unlocks ranked by USD value and % of circulating supply |
| `GET /v1/fdv-overhang-screener` | $0.01 (10000 atomic USDC) | Tokens ranked by FDV / circulating mcap overhang, locked %, emission inflation |
| `GET /v1/unlock-shock-brief` | $0.02 (20000 atomic USDC) | Unlock supply-shock score vs 24h volume + FDV overhang, structured agent brief |

All paid routes work with **zero query parameters**.

### `/v1/upcoming-unlocks`
Optional: `days` (default 30, 1-90; typical 7/30/90), `limit` (default 25, 1-100). Returns
`unlocks_ranked_by_usd_value` and `unlocks_ranked_by_pct_of_circulating_supply` (each event: token, `unlock_type` =
`cliff` / `recurring_cliffs` / `linear_emissions`, unlock date, days to unlock, token amount, USD value, % of circulating
supply, recipient allocations, price, 24h volume, ranks in both orderings) and `tokens_ranked_by_total_unlock_usd`
(per-token totals in the window, next cliff, unlock USD / 24h volume). Frequent (>4) cliffs per token in the window are
aggregated into one `recurring_cliffs` row.

### `/v1/fdv-overhang-screener`
Optional: `min_mcap_usd` (default 0), `limit` (default 25, 1-100). Returns `tokens_ranked_by_fdv_overhang` with price,
market cap, FDV, FDV/mcap ratio, circulating and fully diluted supply, circulating %, locked/uncirculated % of supply,
scheduled 30d/365d emissions, annual emission inflation % of circulating supply and `emission_pressure`
(low / moderate / high / very_high), plus `tokens_ranked_by_emission_inflation`.

### `/v1/unlock-shock-brief`
Optional: `token` or `symbol` (slug, name or symbol, e.g. `arb`, `sui`, `ondo`), `days` (default 30, 1-90).
Omitted token = market-wide brief. Single token: shock metrics for the window, 7/30/90d windows, upcoming cliffs (90d),
allocation breakdown, risk flags and `agent_brief`. Market-wide: totals, shock-level counts, `top_supply_shocks`,
`largest_unlocks_by_usd`, `hardest_to_absorb_vs_volume`, `agent_brief`. Unknown token returns HTTP 400.

`days_of_volume_to_absorb` = unlock USD in window / 24h trading volume. `shock_score` 0-100 = absorption (up to 50,
log-scaled days of volume) + dilution (up to 25, unlock % of circulating supply, 10% = max) + FDV overhang (up to 25,
FDV/mcap 4x = max). Levels: low < 30, moderate < 50, high < 70, severe >= 70.

## Upstream sources (public, unauthenticated)

- https://defillama-datasets.llama.fi/emissionsProtocolsList and https://defillama-datasets.llama.fi/emissions/{slug}
  (the `api.llama.fi/emissions` endpoints are DefiLlama Pro-only and return HTTP 402; the public datasets host behind
  defillama.com/unlocks is used instead)
- https://api.coingecko.com/api/v3/coins/markets?vs_currency=usd&ids=... (price, circulating/total/max supply, mcap, FDV, 24h volume)
- https://api.coinpaprika.com/v1/tickers (fallback market data, matched by name)

## Data notes

- Unlock amounts: discrete cliff events from the schedule's unlock events plus the net change in cumulative unlocked
  supply over the window (linear vesting, staking/farming emissions), net of burns.
- FDV = max(CoinGecko FDV, price x fully diluted supply); fully diluted supply = max supply, else total supply, else final
  scheduled emissions.
- Excluded (listed under `coverage.excluded`): tokenized stocks in the emissions dataset (share-count schedules),
  tokens whose schedule supply is >10x their market supply (unit mismatch), and tokens with no circulating supply / mcap.
- Emission schedules are cached 6 h (370 files, ~470 MB downloaded, parsed and compacted one at a time; peak memory
  ~170 MB); market data and joined results 5 min. Stale cache is served if a refresh fails; failed sources are listed in
  `upstream_errors`. HTTP 502 only if no usable data. Upstream timeout 30 s with retries (429/5xx backoff).
- Informational only; not financial advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://token-unlocks-emissions-intel.onrender.com.

## Render

Root directory token-unlocks-emissions-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live DeFiLlama / CoinGecko / CoinPaprika
    python smoke_local.py http://127.0.0.1:8415
