import http from "node:http";
import { CONFIG } from "./config.js";
import { buildSnapshot, freeDashboard, freeSample, fullArbs, fullMovers, marketEdge } from "./polymarket.js";
import { build402Payload, buildPaymentRequirements, verifyAndSettleX402, getPayaiFeePayer } from "./x402.js";
import { validateAndConsumeKey, verifyAndClaimSolanaKey } from "./keys.js";
import { renderDashboard } from "./dashboard.js";
import { handleMcpJsonRpc, mcpInfo } from "./mcp-http.js";

function isLocalHost(host) {
  const h = String(host || "").toLowerCase();
  return !h || /^(localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[::1\]|::1)(:\d+)?$/.test(h);
}

/** PUBLIC_BASE_URL env, else x-forwarded-proto + host for public hosts. Never advertises localhost for public requests. */
export function computeBaseUrl(req) {
  const env = (process.env.PUBLIC_BASE_URL || "").trim().replace(/\/+$/, "");
  if (env) return env;
  const host = String(req.headers["x-forwarded-host"] || req.headers.host || "").split(",")[0].trim();
  if (!isLocalHost(host)) {
    const fwd = String(req.headers["x-forwarded-proto"] || "").split(",")[0].trim().toLowerCase();
    return (fwd === "http" ? "http" : "https") + "://" + host;
  }
  const localHost = host || ("localhost:" + CONFIG.port);
  const fwd = String(req.headers["x-forwarded-proto"] || "http").split(",")[0].trim().toLowerCase();
  return (fwd === "https" ? "https" : "http") + "://" + localHost;
}

const CORS = {
  "Access-Control-Allow-Origin": "*",
  "Access-Control-Allow-Headers": "Content-Type, Accept, X-API-Key, Authorization, PAYMENT-SIGNATURE, X-PAYMENT, MCP-Protocol-Version, Mcp-Session-Id",
  "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
  "Access-Control-Expose-Headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE, X-Quota-Remaining, MCP-Protocol-Version"
};

function sendJson(res, status, data, extra = {}) {
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8", ...CORS, ...extra });
  res.end(JSON.stringify(data, null, 2));
}
function sendHtml(res, status, html) {
  res.writeHead(status, { "Content-Type": "text/html; charset=utf-8", "Cache-Control": "no-cache" });
  res.end(html);
}
async function readJsonBody(req, maxBytes = 65536) {
  const chunks = [];
  let total = 0;
  for await (const c of req) {
    total += c.length;
    if (total > maxBytes) throw new Error("Request body too large");
    chunks.push(c);
  }
  const raw = Buffer.concat(chunks).toString("utf8");
  return raw ? JSON.parse(raw) : {};
}
function extractApiKey(req) {
  const direct = req.headers["x-api-key"];
  if (typeof direct === "string" && direct.trim()) return direct.trim();
  const auth = req.headers["authorization"];
  if (typeof auth === "string" && auth.toLowerCase().startsWith("bearer ")) return auth.slice(7).trim();
  return null;
}

async function gatePaidRequest(req, res, ep, resourceUrl, baseUrl, endpointKey = null) {
  const apiKey = extractApiKey(req);
  if (apiKey) {
    const check = validateAndConsumeKey(apiKey);
    if (!check.valid) {
      sendJson(res, check.reason === "quota_exceeded" ? 429 : 401, { error: "API key rejected", reason: check.reason, upgradeUrl: `${baseUrl}/#pro` });
      return null;
    }
    return { rail: "api-key", headers: { "X-Quota-Remaining": String(check.remaining) } };
  }
  const sig = req.headers["payment-signature"] || req.headers["x-payment"];
  if (typeof sig === "string" && sig.trim()) {
    const requirements = await buildPaymentRequirements({ resourceUrl, amountAtomic: ep.amountAtomic, description: ep.description });
    const settled = await verifyAndSettleX402(sig.trim(), requirements);
    if (settled.ok) return { rail: "x402", headers: { "PAYMENT-RESPONSE": settled.receiptHeader } };
    const { body, headerValue } = await build402Payload({ baseUrl, resourceUrl, amountAtomic: ep.amountAtomic, description: ep.description, endpointKey });
    sendJson(res, 402, { ...body, paymentError: { reason: settled.reason, message: settled.message } }, { "PAYMENT-REQUIRED": headerValue });
    return null;
  }
  const { body, headerValue } = await build402Payload({ baseUrl, resourceUrl, amountAtomic: ep.amountAtomic, description: ep.description, endpointKey });
  sendJson(res, 402, body, { "PAYMENT-REQUIRED": headerValue });
  return null;
}

async function checkPaidAccess(req, ep, resourceUrl, baseUrl, endpointKey = null) {
  const apiKey = extractApiKey(req);
  if (apiKey) {
    const check = validateAndConsumeKey(apiKey);
    if (!check.valid) return { ok: false, status: check.reason === "quota_exceeded" ? 429 : 401, body: { error: "API key rejected", reason: check.reason } };
    return { ok: true, rail: "api-key" };
  }
  const sig = req.headers["payment-signature"] || req.headers["x-payment"];
  if (typeof sig === "string" && sig.trim()) {
    const requirements = await buildPaymentRequirements({ resourceUrl, amountAtomic: ep.amountAtomic, description: ep.description });
    const settled = await verifyAndSettleX402(sig.trim(), requirements);
    if (settled.ok) return { ok: true, rail: "x402" };
    const { body } = await build402Payload({ baseUrl, resourceUrl, amountAtomic: ep.amountAtomic, description: ep.description, endpointKey });
    return { ok: false, status: 402, body: { ...body, paymentError: { reason: settled.reason, message: settled.message } } };
  }
  const { body } = await build402Payload({ baseUrl, resourceUrl, amountAtomic: ep.amountAtomic, description: ep.description, endpointKey });
  return { ok: false, status: 402, body };
}

function pricing(baseUrl) {
  return {
    product: "PolyEdge Pro",
    publisher: CONFIG.publisher,
    payment: { chain: "Solana", asset: "USDC", mint: CONFIG.solanaUsdcMint, payTo: CONFIG.payToSolana },
    x402: {
      protocol: "x402 v2",
      facilitator: CONFIG.payaiFacilitatorUrl,
      networks: [
        { chain: "Base", network: CONFIG.baseNetworkV2, asset: CONFIG.baseUsdcContract, payTo: CONFIG.payToBase },
        { chain: "Solana", network: CONFIG.solanaNetworkV2, asset: CONFIG.solanaUsdcMint, payTo: CONFIG.payToSolana }
      ]
    },
    proKeys: Object.fromEntries(Object.entries(CONFIG.tiers).map(([k, t]) => [k, { name: t.name, priceUsdc: t.priceUsd, durationDays: t.durationDays, callQuota: t.quota }])),
    claim: { method: "POST", url: `${baseUrl}/v1/keys/claim`, body: { txSig: "<solana transaction signature>", tier: "monthly | quarterly", email: "optional" } },
    payPerCallX402: Object.values(CONFIG.endpoints).map((e) => ({ path: e.path, price: e.priceUsd, description: e.description })),
    free: ["/", "/v1/sample", "/v1/dashboard", "/health", "MCP tool get_free_polymarket_snapshot"],
    mcp: `${baseUrl}/mcp`
  };
}

export function createPolyEdgeServer({ rpcFetch = fetch } = {}) {
  return http.createServer(async (req, res) => {
    const started = Date.now();
    try {
      if (req.method === "OPTIONS") { res.writeHead(204, CORS); res.end(); return; }
      const baseUrl = computeBaseUrl(req);
      const url = new URL(req.url || "/", "http://internal");
      const pathname = url.pathname.replace(/\/+$/, "") || "/";

      // Glama ownership verification
      if ((req.method === "GET" || req.method === "HEAD") && pathname === "/.well-known/glama.json") {
        const glamaBody = '{"$schema":"https://glama.ai/mcp/schemas/connector.json","claim":"glama_claim_Y7PVV41Xbtg_GJt9CafKCVvak73kjilN"}';
        res.writeHead(200, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(glamaBody) });
        res.end(req.method === "HEAD" ? undefined : glamaBody);
        return;
      }

      if (req.method === "GET" && (pathname === "/.well-known/x402" || pathname === "/.well-known/x402.json")) {
        const feePayer = await getPayaiFeePayer();
        return sendJson(res, 200, {
          version: 1,
          x402Version: 2,
          service: CONFIG.brand,
          publisher: CONFIG.publisher,
          facilitator: CONFIG.payaiFacilitatorUrl,
          networks: [CONFIG.baseNetworkV2, CONFIG.solanaNetworkV2],
          payTo: { base: CONFIG.payToBase, solana: CONFIG.payToSolana },
          resources: Object.values(CONFIG.endpoints).map((ep) => `${baseUrl}${ep.path}`),
          endpoints: Object.values(CONFIG.endpoints).map((ep) => ({
            resource: `${baseUrl}${ep.path}`,
            method: "GET",
            description: ep.description,
            mimeType: "application/json",
            accepts: [
              { scheme: "exact", network: CONFIG.baseNetworkV2, amount: ep.amountAtomic, asset: CONFIG.baseUsdcContract, payTo: CONFIG.payToBase, extra: { name: "USD Coin", version: "2" } },
              { scheme: "exact", network: CONFIG.solanaNetworkV2, amount: ep.amountAtomic, asset: CONFIG.solanaUsdcMint, payTo: CONFIG.payToSolana, extra: { feePayer } }
            ]
          }))
        });
      }

      if (req.method === "GET" && pathname === "/") return sendHtml(res, 200, renderDashboard(baseUrl));

      if (req.method === "GET" && pathname === "/health") {
        let upstream = null;
        try {
          const s = await buildSnapshot();
          upstream = { ok: true, generatedAt: s.generatedAt, eventsScanned: s.stats.eventsScanned, marketsScanned: s.stats.marketsScanned, stale: Boolean(s.stale) };
        } catch (e) { upstream = { ok: false, error: e.message }; }
        return sendJson(res, upstream.ok ? 200 : 503, { status: upstream.ok ? "ok" : "degraded", service: "polyedge", version: "1.0.0", polymarket: upstream, uptimeSec: Math.round(process.uptime()) });
      }

      if (req.method === "GET" && (pathname === "/v1/sample" || pathname === "/v1/dashboard")) {
        const s = await buildSnapshot();
        return sendJson(res, 200, pathname === "/v1/sample" ? freeSample(s) : freeDashboard(s), { "Cache-Control": "no-store" });
      }

      if (req.method === "GET" && pathname === "/v1/pricing") return sendJson(res, 200, pricing(baseUrl));

      if ((req.method === "GET" || req.method === "POST") && pathname === "/v1/keys/claim") {
        if (req.method === "GET") return sendJson(res, 200, pricing(baseUrl).claim);
        let body;
        try { body = await readJsonBody(req); } catch { return sendJson(res, 400, { error: "Invalid JSON body" }); }
        const tier = String(body.tier || "monthly").toLowerCase();
        const result = await verifyAndClaimSolanaKey({ txSig: body.txSig || body.signature, tierKey: tier, email: body.email || null, rpcFetch });
        if (!result.ok) {
          const msg = result.status === 400 && /tier/i.test(result.error || "") ? "Invalid tier. Choose monthly ($19 USDC / 30 days) or quarterly ($49 USDC / 90 days)." : result.error;
          return sendJson(res, result.status, { ok: false, error: msg });
        }
        return sendJson(res, 201, { ok: true, ...result.key, usage: "Send header X-API-Key: <apiKey> (or Authorization: Bearer <apiKey>) on /v1/arbs, /v1/movers, /v1/markets/:slug and POST /mcp." });
      }

      if (req.method === "GET" && pathname === "/v1/arbs") {
        const ep = CONFIG.endpoints.arbs;
        const gate = await gatePaidRequest(req, res, ep, `${baseUrl}${pathname}`, baseUrl, "arbs");
        if (!gate) return;
        const s = await buildSnapshot();
        return sendJson(res, 200, fullArbs(s, { limit: Number(url.searchParams.get("limit") || 100), kind: url.searchParams.get("kind") }), gate.headers);
      }

      if (req.method === "GET" && pathname === "/v1/movers") {
        const ep = CONFIG.endpoints.movers;
        const gate = await gatePaidRequest(req, res, ep, `${baseUrl}${pathname}`, baseUrl, "movers");
        if (!gate) return;
        const s = await buildSnapshot();
        return sendJson(res, 200, fullMovers(s, { limit: Number(url.searchParams.get("limit") || 50) }), gate.headers);
      }

      const mm = pathname.match(/^\/v1\/markets\/([^/]+)$/);
      if (req.method === "GET" && mm) {
        const ep = CONFIG.endpoints.marketEdge;
        const gate = await gatePaidRequest(req, res, ep, `${baseUrl}${pathname}`, baseUrl, "marketEdge");
        if (!gate) return;
        const s = await buildSnapshot();
        const data = await marketEdge(s, decodeURIComponent(mm[1]));
        if (!data) return sendJson(res, 404, { error: `No Polymarket market or event found for slug '${mm[1]}'` }, gate.headers);
        return sendJson(res, 200, data, gate.headers);
      }

      if (pathname === "/mcp") {
        if (req.method === "GET") return sendJson(res, 200, mcpInfo(baseUrl));
        if (req.method === "DELETE") { res.writeHead(204, CORS); res.end(); return; }
        if (req.method === "POST") {
          let body;
          try { body = await readJsonBody(req, 262144); } catch { return sendJson(res, 400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } }); }
          const out = await handleMcpJsonRpc(body, {
            baseUrl,
            gate: (ep, resourceUrl) => checkPaidAccess(req, ep, resourceUrl, baseUrl)
          });
          if (out.body === null) { res.writeHead(202, CORS); res.end(); return; }
          return sendJson(res, out.status, out.body, { "MCP-Protocol-Version": "2025-06-18" });
        }
      }

      return sendJson(res, 404, { error: "Not Found", docs: `${baseUrl}/` });
    } catch (err) {
      return sendJson(res, 500, { error: "Internal Server Error", message: err?.message || String(err) });
    } finally {
      if (process.env.POLYEDGE_LOG) console.log(`${req.method} ${req.url} ${res.statusCode} ${Date.now() - started}ms`);
    }
  });
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const server = createPolyEdgeServer();
  server.listen(CONFIG.port, CONFIG.host, () => {
    console.log(`[PolyEdge] listening on ${CONFIG.host}:${CONFIG.port}`);
    buildSnapshot().catch((e) => console.error("[PolyEdge] warm-up failed:", e.message));
  });
}
