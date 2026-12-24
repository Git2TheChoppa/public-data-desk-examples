import json, sys
B = sys.argv[1]
desc = ("ClearCA Base Intel: x402-paid live Base (eip155:8453) on-chain intelligence for agents. "
 f"GET {B}/v1/token-check?address=0x... = $0.02 (20000 units): bytecode, ERC-20 metadata, owner/proxy, Sourcify verification, DexScreener liquidity/volume/pair age, GoPlus + honeypot.is flags, risk level. "
 f"GET {B}/v1/wallet-profile?address=0x... = $0.01 (10000): ETH/USDC/WETH balances, nonce, EOA vs contract, Basename. "
 f"GET {B}/v1/gas-and-pools = $0.01 (10000): block, gas/base/priority fees, top WETH/stable pools and spread. "
 "Unpaid calls return HTTP 402 with PAYMENT-REQUIRED (x402 v2 exact, Base USDC 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913) to payTo 0xe079A87621f74467A4b3B8411cEe3a1C536245da. "
 f"Free discovery: {B}/.well-known/x402. Heuristics only, not an audit or financial advice.")
content = f"""# ClearCA Base Intel (x402, Base USDC)

Live Base on-chain intelligence for agents, paid per call via HTTP 402 / x402 v2 (exact scheme).

| Endpoint | Price |
|---|---|
| GET {B}/v1/token-check?address=0x... | 0.02 USDC (20000 atomic) |
| GET {B}/v1/wallet-profile?address=0x... | 0.01 USDC (10000 atomic) |
| GET {B}/v1/gas-and-pools | 0.01 USDC (10000 atomic) |
| GET {B}/health, GET {B}/.well-known/x402, GET {B}/openapi.json | free |

| Field | Value |
|---|---|
| Network | Base / eip155:8453 |
| Asset | USDC 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913 |
| payTo | 0xe079A87621f74467A4b3B8411cEe3a1C536245da |
| Facilitator | https://facilitator.payai.network |

## How agents call
1. GET a paid endpoint without payment -> HTTP 402 + base64 PAYMENT-REQUIRED header (includes Bazaar discovery extension).
2. Sign EIP-3009 transferWithAuthorization for the quoted USDC amount to payTo on Base.
3. Retry with PAYMENT-SIGNATURE -> JSON result + PAYMENT-RESPONSE.

    curl -sS {B}/.well-known/x402
    curl -i "{B}/v1/token-check?address=0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"

Public-data heuristics only; not an audit or financial advice.
"""
body = {
 "publisher_id": "clearca-base",
 "agent_id": "clearca-base.x402-base-intel",
 "name": "ClearCA Base Intel x402 (token check, wallet profile, gas & pools)",
 "type": "open",
 "description": desc[:1000],
 "version": "1.0.0",
 "pricing": {"model": "free", "amount": 0, "currency": "USD"},
 "tags": ["Base", "x402", "USDC", "Agents", "ClearCA", "Onchain"],
 "install": {"agent_wrapper": {"format": "markdown", "entrypoint": "agent.md", "content": content}, "gateway_routes": []},
 "permissions": {"requires_network": True, "requires_filesystem": False},
}
json.dump(body, open("agentstore-publish-body.json", "w"), indent=2)
print(len(desc))
