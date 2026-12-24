# EVM Gas, Blob Fee & L2 Sequencer Cost Intel

x402-paid (v2, exact scheme, USDC on Base `eip155:8453`) micro-API for agents. Paid routes answer HTTP 402 with a
`PAYMENT-REQUIRED` header; buyers sign an EIP-3009 `transferWithAuthorization`, and the PayAI facilitator
(`https://facilitator.payai.network`) verifies and settles to `payTo` `0xe079A87621f74467A4b3B8411cEe3a1C536245da`.
The seller needs no private key.

Public base URL: https://evm-gas-blob-intel.onrender.com

## Endpoints

| Route | Price | Description |
|---|---|---|
| `GET /` | free | Service index |
| `GET /health` | free | Health + payment config |
| `GET /.well-known/x402` | free | x402 discovery catalog (Bazaar extensions, MCP tool hints) |
| `GET /openapi.json` | free | OpenAPI schema |
| `GET /v1/l1-gas-blobs` | $0.01 (10000 atomic USDC) | Ethereum L1 base fee, priority fee percentiles, blob base fee/utilization, USD costs |
| `GET /v1/l2-fee-comparison` | $0.01 (10000 atomic USDC) | Base / Arbitrum / Optimism / Polygon fees and USD costs, cheapest first |
| `GET /v1/execution-cost-brief` | $0.02 (20000 atomic USDC) | Cheapest chain, L1-vs-L2 savings multiple, timing regime, agent brief |

All paid routes work with **zero query parameters**.

### `/v1/l1-gas-blobs`
No parameters. Returns next-block `base_fee_gwei` / `base_fee_wei`, `priority_fee_gwei` percentiles p10/p25/p50/p75/p90
(medians over the last 10 blocks), `gas_price_gwei`, `effective_gas_price_gwei` (base + p50 priority),
`base_fee_stats_gwei` (min/median/max and current percentile over the last ~120 blocks), `blob_market`
(blob base fee in wei and gwei, blob gas utilization latest/avg-10, blob gas used, excess blob gas, trend, cost per blob),
`estimated_costs` for ETH transfer (21,000 gas), ERC-20 transfer (65,000 gas) and Uniswap v3 swap (150,000 gas) in ETH and USD,
`execution_timing_regime` (`low` / `normal` / `congested`) and `sources`.

### `/v1/l2-fee-comparison`
Optional: `chains` (comma-separated: `base`, `arbitrum`, `optimism`, `polygon`; aliases `arb`, `op`, `pol`, `matic`).
Returns `ranked_by_swap_cost`: per chain gas price, base fee, priority fee percentiles, native token USD price, L1 data fee
details and estimated costs (execution + L1 data fee) for ETH transfer, ERC-20 transfer and DEX swap, with
`rank_by_operation`; plus `cheapest_chain` per operation, an `ethereum_l1_reference`, and `upstream_errors`.
Unknown chain returns HTTP 400 (after payment).

### `/v1/execution-cost-brief`
Optional: `operation` = `swap` (default), `erc20_transfer`, `eth_transfer`. Returns `recommendation`
(cheapest chain and cost, cheapest L2, L1 cost, `l1_vs_cheapest_l2_savings_multiple`, USD savings, timing regime, action),
`ranking_cheapest_first` across Ethereum + the four L2s, `ethereum_l1` (fees, blob market, regime), `l2_chains`,
and `agent_brief`. Unknown operation returns HTTP 400 (after payment).

Timing regime: `congested` = L1 base fee >= 30 gwei, or >= 90th percentile of the last ~120 blocks with base >= 5 gwei,
or blocks >= 90% full with base >= 10 gwei; `low` = base < 3 gwei, <= 60th percentile and blocks < 75% full; otherwise `normal`.

## Upstream sources (public, unauthenticated, no keys)

- Ethereum L1 RPCs: ethereum-rpc.publicnode.com, rpc.flashbots.net, eth.drpc.org, mainnet.gateway.tenderly.co, cloudflare-eth.com
  (`eth_feeHistory`, `eth_blobBaseFee`, `eth_gasPrice`, latest block)
- Base RPCs: mainnet.base.org, base-rpc.publicnode.com, base.drpc.org, base-mainnet.public.blastapi.io, base.gateway.tenderly.co
- Arbitrum RPCs: arb1.arbitrum.io/rpc, arbitrum-one-rpc.publicnode.com, arbitrum.drpc.org, arbitrum-one.public.blastapi.io
- Optimism RPCs: mainnet.optimism.io, optimism-rpc.publicnode.com, optimism.drpc.org, optimism.gateway.tenderly.co
- Polygon RPCs: polygon-bor-rpc.publicnode.com, polygon.drpc.org, polygon-rpc.com, polygon.gateway.tenderly.co
- ETH / POL USD: Coinbase spot (`ETH-USD`, `POL-USD`/`MATIC-USD`), fallback CoinPaprika, then CoinGecko

## Data notes

- Each chain tries its RPC list in order until one returns feeHistory + latest block; JSON-RPC batches are chunked to
  <= 3 calls (drpc free plan limit). `eth_blobBaseFee` is requested separately and falls back to feeHistory `baseFeePerBlobGas`.
- L2 totals add L1 data-posting fees: OP Stack Fjord formula from the GasPriceOracle predeploy (Base, Optimism) and
  ArbGasInfo per-L1-calldata-byte price (Arbitrum), using approximate calldata sizes. Estimates, not exact quotes.
- Gas cached 20 s, prices cached 60 s; stale cache is served if a refresh fails; failures are listed in `upstream_errors`
  (an unavailable L2 is skipped). HTTP 502 only if no usable data. RPC timeout 6 s.
- Informational only; not financial advice.

## Run

    pip install -r requirements.txt
    uvicorn app:app --host 0.0.0.0 --port $PORT

Public URL used in the 402 resource field: RENDER_EXTERNAL_URL, else PUBLIC_BASE_URL, else
https://evm-gas-blob-intel.onrender.com.

## Render

Root directory evm-gas-blob-intel, build `pip install -r requirements.txt`,
start `uvicorn app:app --host 0.0.0.0 --port $PORT`, health check /health.

## Tests

    python test_handlers.py                 # direct handler tests vs live public RPCs / price APIs
    python smoke_local.py http://127.0.0.1:8417
