# ClearCA Base Intel — STATUS (2026-12-23 ~1:47 PM AKST)

- Public (cloudflared quick tunnel, ephemeral): https://mpeg-discount-album-wash.trycloudflare.com
- Local: http://127.0.0.1:8405 (uvicorn), tunnel cloudflared --protocol http2 (QUIC timed out on this box)
- Smoke: see smoke-public.txt. CDP validate: all 3 paid routes valid:true, simulation accepted, bazaar extension present.
- Bazaar indexing: no public submit endpoint; indexed only after first settled payment via the facilitator. CDP merchant lookup for payTo: 0 resources. Not self-paid.
- AgentStore clearca-base.x402-base-intel: NOT published. Publisher clearca-base returns 404; creating it returns 500 "Failed to create publisher"; /api/agents list returns 500. Body ready in agentstore-publish-body.json.

## 2026-12-23 ~4:05 PM AKST — Render follow-up
- No Render API key/CLI auth on box (no ~/.render, no RENDER_API_KEY env). Existing Render apps were created via dashboard (New > Web Service > connect GitHub repo).
- GH_TOKEN env is invalid (401); stored gh login works for Git2TheChoppa.
- Prepared for Render: render.yaml, Procfile, pinned requirements.txt; app now falls back to RENDER_EXTERNAL_URL for the 402 resource URL (tested locally: resource = https://clearca-base-intel.onrender.com/...).
- Git2TheChoppa/clearca-base-intel not created (pointless until Render can deploy). No self-settle performed.
