# ClearCA Base Intel — x402 Base USDC micro-API

Standalone FastAPI service (separate from /workspace/x402-brief). Live Base on-chain intelligence, paid per call in USDC on Base via x402 v2 (exact scheme).

| Endpoint | Price |
|---|---|
| GET /v1/token-check?address=0x... | $0.02 USDC (20000 atomic) |
| GET /v1/wallet-profile?address=0x... | $0.01 USDC (10000 atomic) |
| GET /v1/gas-and-pools | $0.01 USDC (10000 atomic) |
| GET /, /health, /.well-known/x402, /openapi.json | free |

- payTo: 0xe079A87621f74467A4b3B8411cEe3a1C536245da
- asset: Base USDC 0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913 (eip155:8453)
- facilitator: https://facilitator.payai.network (supports the bazaar extension; xpay.sh was returning 503)
- 402 responses carry the Bazaar discovery extension (input schema + output example) and serviceName/tags.
- Public URL: see PUBLIC_URL.txt (cloudflared quick tunnel; ephemeral).
- Run/restart: ./start.sh ; smoke: .venv/bin/python smoke.py "$(cat PUBLIC_URL.txt)" ; handler test: .venv/bin/python test_handlers.py
- No self-pay.
