# DeFi Security, Hacks & DAO Governance Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://defi-security-gov-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/recent-hacks` | $0.01 (10000 atomic USDC) | Recent DeFi hacks/exploits from DefiLlama |
| `GET /v1/active-dao-votes` | $0.01 (10000 atomic USDC) | Live Snapshot governance proposals across Aave, Arbitrum, Uniswap, Lido, ENS, Optimism |
| `GET /v1/protocol-risk-brief` | $0.02 (20000 atomic USDC) | Hack exposure + live governance + heuristic risk score + agent brief |

All paid routes work with **zero query parameters**.

### `/v1/recent-hacks`
Optional: `days` (default 90, 1-3650), `chain` (e.g. `Base`), `technique` (substring on technique or classification,
e.g. `oracle`), `limit` (default 25, 1-200). Returns the incident list (date, name, USD lost, chains, classification,
technique, target type, bridge flag, returned funds, description), window stats (incidents, total lost, returned,
median loss, bridge hacks, last 7 days, largest incident) and breakdowns by technique, classification, chain and target type.

### `/v1/active-dao-votes`
Optional: `space` (Snapshot space id) or `dao` (`aave`, `arbitrum`, `uniswap`, `lido`, `ens`, `optimism`),
`state` (`active` default, `pending`, `closed`, `all`), `limit` (default 25, 1-100). Each proposal has title, DAO,
space, start/end, time remaining, choices with scores and share %, quorum, voter count, leading choice, body excerpt
and link. When `state=active` (or `pending`) returns fewer than 5 proposals, `recent_closed_fallback` lists the most
recently closed proposals for context.

Tracked Snapshot spaces (verified live): `aavedao.eth` (Aave; `aave.eth` does not exist), `arbitrumfoundation.eth`,
`uniswapgovernance.eth`, `lido-snapshot.eth`, `ens.eth`, `opcollective.eth`. Any other `*.eth` space id is accepted.

### `/v1/protocol-risk-brief`
Optional: `protocol` (e.g. `aave`, `uniswap`, `arbitrum`, `curve`). Omitted = market-wide DeFi security and governance
brief. Combines DefiLlama hack exposure matching the protocol (name match; for chain DAOs such as Arbitrum/Optimism,
name or chain match), live Snapshot governance for the matched DAO, market-wide context, a transparent heuristic
0-100 risk score (low < 25, moderate < 55, high >= 55) with factors, and a structured `agent_brief`.

## Upstream sources (public, unauthenticated)

- https://api.llama.fi/hacks
- https://hub.snapshot.org/graphql

## Data notes

- Multi-chain incidents count their full amount under each listed chain in `breakdown_by_chain`.
- The risk score is a transparent heuristic, not an audit.
- Upstream failures degrade gracefully: failed sources are listed in `upstream_errors` and the response still returns.
  HTTP 502 only if every source needed by a route fails. Unknown `dao`/`state` values return HTTP 400.
- Caching: DefiLlama hacks 10 min, Snapshot proposals 120 s. Upstream timeout 20 s with one retry.
- Informational only; not security or financial advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://defi-security-gov-intel.onrender.com.

## Render

Root directory defi-security-gov-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live DefiLlama + Snapshot APIs
    python smoke_local.py http://127.0.0.1:8413
