# FilingPulse — Real-Time SEC Form 4 Insider Trading & Catalyst API + MCP Server

> Built by **Public Data Desk** · Support: `ekhobot@mail.grokbot.com`

**FilingPulse** turns raw SEC EDGAR Form 4 XML filings, 8-K material events, SC 13D/13G activist stakes, and S-3/424B5 dilution alerts into clean, AI-agent-ready JSON — with multi-insider **Cluster-Buy Conviction Scores (0–100)**.

## Dual Autonomous Payment Rails (Zero Signup / Zero KYC)

1. **x402 Per-Call USDC Micropayments on Solana** (via [PayAI Facilitator](https://facilitator.payai.network), gas sponsored — payers only need USDC):
   - `GET /v1/insider/recent` — **$0.01 USDC**
   - `GET /v1/insider/ticker/:ticker` — **$0.02 USDC**
   - `GET /v1/signals/cluster-buys` — **$0.05 USDC**
   - `GET /v1/filings/events/:ticker` — **$0.02 USDC**
   - `GET /v1/bundle/company-intel/:ticker` — **$0.05 USDC**
2. **Self-Serve Monthly API Keys (Solana USDC On-Chain Verification)**:
   - **Starter**: **$29 / 30 days** (5,000 calls)
   - **Pro**: **$79 / 30 days** (25,000 calls)
   - **Quant / Agency**: **$199 / 30 days** (100,000 calls)
   - Send USDC (Solana SPL mint `EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v`) to `CDYwXPcDMGr3pBn7ssEJHE1xVrRyGdphVfkvMjWePuxj`, then `POST /v1/keys/claim` with your `txSig` and `tier` to receive your `fp_live_...` key instantly.

## Quickstart

```bash
# Start the HTTP API + Landing Page
npm start

# Run the end-to-end test suite (live SEC EDGAR + x402 + MCP)
npm test

# Run the MCP stdio server for Claude Desktop / Cursor / AI agents
FILINGPULSE_API_URL=http://localhost:4020 FILINGPULSE_API_KEY=fp_live_... npm run mcp
```

## Free Endpoints

- `GET /` — Interactive landing page & live sample tester
- `GET /health` — Healthcheck
- `GET /v1/pricing` — Machine-readable pricing, Solana wallet, and PayAI feePayer
- `GET /.well-known/x402` — x402 v2 discovery manifest
- `GET /v1/sample` — Live sample of 3 recent SEC Form 4 filings

## Disclaimer

FilingPulse parses official public SEC EDGAR filings for informational and research purposes only. Nothing returned by this API constitutes financial or investment advice.

## PayAI Bazaar Discovery (x402 v2)

Every unpaid `402` response from the 5 paid endpoints includes a top-level `resource` object (`serviceName: FilingPulse`, tags) and an `extensions.bazaar` discovery declaration (`info.input`, `info.output.example`, `schema`; dynamic `:ticker` routes also carry `routeTemplate` plus a declared `AAPL` path-param example). The same object is mirrored in the base64 `PAYMENT-REQUIRED` header. Declarations validate against the official `@x402/extensions` `validateDiscoveryExtension` / `validateDiscoveryExtensionSpec`. PayAI indexes a resource after a payment that echoes the declaration, and only for permanent public hosts (tunnel hosts such as `serveo` are rejected as `resource_host_ephemeral`).

## n8n Pro Pack — $39 USDC Instant Download

- `GET /packs/n8n-pro` — checkout page (HTML) or JSON details with `?format=json`
- `POST /v1/packs/n8n-pro/claim` — body `{"txSig":"..."}`; verifies a confirmed Solana mainnet transaction crediting at least 39 USDC to `CDYwXPcDMGr3pBn7ssEJHE1xVrRyGdphVfkvMjWePuxj`, blocks replay (shared claimed-tx registry with `/v1/keys/claim`, so one payment can never buy both), and returns a signed `downloadToken` + `downloadUrl` (7-day validity). Add `?download=zip` to receive the `.zip` directly.
- `GET /v1/packs/n8n-pro/download?token=...` — `.zip` download; add `&format=json` for a JSON bundle.

Pack files are served from `packs/n8n-pro/` (or `N8N_PRO_PACK_DIR`). The paid pack files are **not** committed to the public examples repo; deploy them alongside the server or set `N8N_PRO_PACK_DIR`. Download tokens are signed with `FILINGPULSE_DOWNLOAD_SECRET` (or a generated secret persisted in the data dir).
