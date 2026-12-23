import http from "node:http";
import { CONFIG } from "./config.js";
import {
  fetchRecentForm4s,
  detectClusterBuys,
  fetchTickerInsiderFlow,
  fetchTickerMaterialEvents,
  fetchCompanyIntelBundle
} from "./sec.js";
import { build402Payload, buildPaymentRequirements, verifyAndSettleX402, getPayaiFeePayer } from "./x402.js";
import { validateAndConsumeKey, verifyAndClaimSolanaKey } from "./keys.js";
import { renderLandingHtml } from "./landing.js";
import {
  packDetails,
  renderPackHtml,
  verifyAndClaimPack,
  signDownloadToken,
  verifyDownloadToken,
  buildPackZip,
  buildPackJsonBundle,
  recordDownload
} from "./packs.js";
import { handleMcpJsonRpc, mcpInfo } from "./mcp-http.js";

function isLocalHost(host) {
  const h = String(host || "").toLowerCase();
  return !h || /^(localhost|127\.\d+\.\d+\.\d+|0\.0\.0\.0|\[::1\]|::1)(:\d+)?$/.test(h);
}

/**
 * Public base URL for links / x402 resource metadata.
 * 1) PUBLIC_BASE_URL env if set.
 * 2) For non-localhost Host headers: (x-forwarded-proto || "https") + "://" + host.
 * 3) Local dev: http://<host>.
 * Never advertises localhost for requests arriving on a public host.
 */
export function computeBaseUrl(req) {
  const env = (process.env.PUBLIC_BASE_URL || "").trim().replace(/\/+$/, "");
  if (env) return env;
  const host = String(req.headers["x-forwarded-host"] || req.headers.host || "").split(",")[0].trim();
  if (!isLocalHost(host)) {
    const fwd = String(req.headers["x-forwarded-proto"] || "").split(",")[0].trim().toLowerCase();
    const proto = fwd === "http" || fwd === "https" ? fwd : "https";
    return proto + "://" + host;
  }
  const localHost = host || req.headers.host || ("localhost:" + CONFIG.port);
  const fwd = String(req.headers["x-forwarded-proto"] || "http").split(",")[0].trim().toLowerCase();
  return (fwd === "https" ? "https" : "http") + "://" + localHost;
}

function sendJson(res, status, data, extraHeaders = {}) {
  const body = JSON.stringify(data, null, 2);
  res.writeHead(status, {
    "Content-Type": "application/json; charset=utf-8",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Headers": "Content-Type, Accept, X-API-Key, Authorization, PAYMENT-SIGNATURE, X-PAYMENT, MCP-Protocol-Version, Mcp-Session-Id",
    "Access-Control-Expose-Headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
    "Access-Control-Expose-Headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE, X-Quota-Remaining, MCP-Protocol-Version",
    ...extraHeaders
  });
  res.end(body);
}

function sendHtml(res, status, html) {
  res.writeHead(status, {
    "Content-Type": "text/html; charset=utf-8",
    "Access-Control-Allow-Origin": "*"
  });
  res.end(html);
}

async function readJsonBody(req, maxBytes = 65536) {
  const chunks = [];
  let total = 0;
  for await (const chunk of req) {
    total += chunk.length;
    if (total > maxBytes) throw new Error("Request body too large");
    chunks.push(chunk);
  }
  const raw = Buffer.concat(chunks).toString("utf8");
  return raw ? JSON.parse(raw) : {};
}

function extractApiKey(req) {
  const direct = req.headers["x-api-key"];
  if (typeof direct === "string" && direct.trim()) return direct.trim();
  const auth = req.headers["authorization"];
  if (typeof auth === "string" && auth.toLowerCase().startsWith("bearer ")) {
    return auth.slice(7).trim();
  }
  return null;
}

async function gatePaidRequest(req, res, endpointCfg, resourceUrl, endpointKey = null, baseUrl = CONFIG.publicBaseUrl) {
  // Rail 1: Prepaid Monthly API Key
  const apiKey = extractApiKey(req);
  if (apiKey) {
    const check = validateAndConsumeKey(apiKey);
    if (!check.valid) {
      sendJson(res, check.reason === "quota_exceeded" ? 429 : 401, {
        error: "API key rejected",
        reason: check.reason,
        upgradeUrl: `${baseUrl}/v1/pricing`
      });
      return null;
    }
    return {
      rail: "api-key",
      headers: { "X-Quota-Remaining": String(check.remaining) }
    };
  }

  // Rail 2: x402 Solana USDC Per-Call Payment
  const paymentSig = req.headers["payment-signature"] || req.headers["x-payment"];
  if (typeof paymentSig === "string" && paymentSig.trim()) {
    const requirements = await buildPaymentRequirements({
      resourceUrl,
      amountAtomic: endpointCfg.amountAtomic,
      description: endpointCfg.description
    });
    const settled = await verifyAndSettleX402(paymentSig.trim(), requirements);
    if (!settled.ok) {
      const { body, headerValue } = await build402Payload({ baseUrl,
        resourceUrl,
        amountAtomic: endpointCfg.amountAtomic,
        description: endpointCfg.description,
        endpointKey
      });
      sendJson(
        res,
        402,
        { ...body, paymentError: { reason: settled.reason, message: settled.message } },
        { "PAYMENT-REQUIRED": headerValue }
      );
      return null;
    }
    return {
      rail: "x402",
      headers: { "PAYMENT-RESPONSE": settled.receiptHeader }
    };
  }

  // Neither rail supplied -> HTTP 402 Payment Required
  const { body, headerValue } = await build402Payload({ baseUrl,
    resourceUrl,
    amountAtomic: endpointCfg.amountAtomic,
    description: endpointCfg.description,
    endpointKey
  });
  sendJson(res, 402, body, { "PAYMENT-REQUIRED": headerValue });
  return null;
}

/** Same two payment rails as gatePaidRequest, but returns a result instead of writing a response (for MCP tool calls). */
async function checkPaidAccess(req, endpointCfg, resourceUrl, endpointKey, baseUrl) {
  const apiKey = extractApiKey(req);
  if (apiKey) {
    const check = validateAndConsumeKey(apiKey);
    if (!check.valid) {
      return { ok: false, status: check.reason === "quota_exceeded" ? 429 : 401, body: { error: "API key rejected", reason: check.reason, upgradeUrl: `${baseUrl}/v1/pricing` } };
    }
    return { ok: true, rail: "api-key" };
  }
  const paymentSig = req.headers["payment-signature"] || req.headers["x-payment"];
  if (typeof paymentSig === "string" && paymentSig.trim()) {
    const requirements = await buildPaymentRequirements({ resourceUrl, amountAtomic: endpointCfg.amountAtomic, description: endpointCfg.description });
    const settled = await verifyAndSettleX402(paymentSig.trim(), requirements);
    if (settled.ok) return { ok: true, rail: "x402" };
    const { body } = await build402Payload({ baseUrl, resourceUrl, amountAtomic: endpointCfg.amountAtomic, description: endpointCfg.description, endpointKey });
    return { ok: false, status: 402, body: { ...body, paymentError: { reason: settled.reason, message: settled.message } } };
  }
  const { body } = await build402Payload({ baseUrl, resourceUrl, amountAtomic: endpointCfg.amountAtomic, description: endpointCfg.description, endpointKey });
  return { ok: false, status: 402, body };
}

export function createFilingPulseServer({ rpcFetch = fetch } = {}) {
  return http.createServer(async (req, res) => {
    try {
      if (req.method === "OPTIONS") {
        res.writeHead(204, {
          "Access-Control-Allow-Origin": "*",
          "Access-Control-Allow-Headers": "Content-Type, Accept, X-API-Key, Authorization, PAYMENT-SIGNATURE, X-PAYMENT, MCP-Protocol-Version, Mcp-Session-Id",
          "Access-Control-Allow-Methods": "GET, POST, OPTIONS"
        });
        res.end();
        return;
      }

      const baseUrl = computeBaseUrl(req);
      const url = new URL(req.url || "/", baseUrl);
      const pathname = url.pathname.replace(/\/+$/, "") || "/";

      // Glama ownership verification
      if ((req.method === "GET" || req.method === "HEAD") && pathname === "/.well-known/glama.json") {
        const glamaBody = '{"$schema":"https://glama.ai/mcp/schemas/connector.json","claim":"glama_claim_Y7PVV41Xbtg_GJt9CafKCVvak73kjilN"}';
        res.writeHead(200, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(glamaBody) });
        res.end(req.method === "HEAD" ? undefined : glamaBody);
        return;
      }

      // Free routes
      if (req.method === "GET" && pathname === "/") {
        sendHtml(res, 200, renderLandingHtml(baseUrl));
        return;
      }

      if (req.method === "GET" && pathname === "/health") {
        sendJson(res, 200, {
          status: "ok",
          service: CONFIG.brand,
          publisher: CONFIG.publisher,
          version: "1.0.0",
          timestamp: new Date().toISOString()
        });
        return;
      }

      if (req.method === "GET" && pathname === "/v1/pricing") {
        const feePayer = await getPayaiFeePayer();
        sendJson(res, 200, {
          service: CONFIG.brand,
          publisher: CONFIG.publisher,
          contact: CONFIG.contactEmail,
          paymentRails: {
            x402: {
              protocol: "x402 v2",
              facilitator: CONFIG.payaiFacilitatorUrl,
              networks: [
                {
                  chain: "Base",
                  network: CONFIG.baseNetworkV2,
                  asset: CONFIG.baseUsdcContract,
                  currency: "USDC (Base ERC-20, 6 decimals)",
                  payTo: CONFIG.payToBase
                },
                {
                  chain: "Solana",
                  network: CONFIG.solanaNetworkV2,
                  asset: CONFIG.solanaUsdcMint,
                  currency: "USDC (Solana SPL, 6 decimals)",
                  payTo: CONFIG.payToSolana,
                  gasSponsoredByFacilitator: true,
                  feePayer
                }
              ],
              network: CONFIG.baseNetworkV2,
              asset: CONFIG.baseUsdcContract,
              payTo: CONFIG.payToBase
            },
            monthlyApiKeys: {
              claimEndpoint: `${baseUrl}/v1/keys/claim`,
              recipientSolanaWallet: CONFIG.payToSolana,
              usdcMint: CONFIG.solanaUsdcMint,
              tiers: CONFIG.tiers
            }
          },
          endpoints: CONFIG.endpoints
        });
        return;
      }

      if (req.method === "GET" && (pathname === "/.well-known/x402" || pathname === "/.well-known/x402.json")) {
        const feePayer = await getPayaiFeePayer();
        sendJson(res, 200, {
          version: 1,
          x402Version: 2,
          service: CONFIG.brand,
          publisher: CONFIG.publisher,
          facilitator: CONFIG.payaiFacilitatorUrl,
          networks: [CONFIG.baseNetworkV2, CONFIG.solanaNetworkV2],
          payTo: {
            base: CONFIG.payToBase,
            solana: CONFIG.payToSolana
          },
          resources: Object.values(CONFIG.endpoints).map((ep) => `${baseUrl}${ep.path}`),
          endpoints: Object.values(CONFIG.endpoints).map((ep) => ({
            resource: `${baseUrl}${ep.path}`,
            method: "GET",
            description: ep.description,
            mimeType: "application/json",
            accepts: [
              {
                scheme: "exact",
                network: CONFIG.baseNetworkV2,
                amount: ep.amountAtomic,
                asset: CONFIG.baseUsdcContract,
                payTo: CONFIG.payToBase,
                extra: { name: "USD Coin", version: "2" }
              },
              {
                scheme: "exact",
                network: CONFIG.solanaNetworkV2,
                amount: ep.amountAtomic,
                asset: CONFIG.solanaUsdcMint,
                payTo: CONFIG.payToSolana,
                extra: { feePayer }
              }
            ]
          }))
        });
        return;
      }

      if (req.method === "GET" && pathname === "/v1/sample") {
        const sample = await fetchRecentForm4s({ days: 7, limit: 3, onlyOpenMarketBuys: false });
        sendJson(res, 200, {
          note: "Free live sample (limited to 3 filings). Use x402 Solana USDC or X-API-Key on /v1/* endpoints for full feeds, ticker history, cluster-buy scores & 8-K/13D catalysts.",
          ...sample
        });
        return;
      }

      if (req.method === "POST" && pathname === "/v1/keys/claim") {
        const body = await readJsonBody(req);
        const result = await verifyAndClaimSolanaKey({
          txSig: body.txSig,
          tierKey: String(body.tier || "").toLowerCase(),
          email: body.email || null,
          rpcFetch
        });
        if (!result.ok) {
          sendJson(res, result.status, { error: result.error, details: result });
          return;
        }
        sendJson(res, 201, {
          message: "Solana USDC payment verified on-chain. Save your API key safely.",
          ...result.key
        });
        return;
      }


      // n8n Pro Pack ($39 USDC) checkout + instant download
      if (req.method === "GET" && pathname === "/packs/n8n-pro") {
        const accept = String(req.headers.accept || "");
        if (url.searchParams.get("format") === "json" || (accept.includes("application/json") && !accept.includes("text/html"))) {
          sendJson(res, 200, packDetails(baseUrl));
        } else {
          sendHtml(res, 200, renderPackHtml(baseUrl));
        }
        return;
      }

      if (req.method === "POST" && pathname === "/v1/packs/n8n-pro/claim") {
        const body = await readJsonBody(req);
        const result = await verifyAndClaimPack({ txSig: body.txSig, rpcFetch });
        if (!result.ok) {
          sendJson(res, result.status, { error: result.error, details: result });
          return;
        }
        const { token, expiresAt } = signDownloadToken(result.orderId);
        if (url.searchParams.get("download") === "zip" || String(req.headers.accept || "").includes("application/zip")) {
          const zip = buildPackZip();
          if (zip) {
            recordDownload(result.orderId);
            res.writeHead(200, {
              "Content-Type": "application/zip",
              "Content-Disposition": 'attachment; filename="public-data-desk-n8n-pro-pack.zip"',
              "X-Download-Token": token,
              "Access-Control-Allow-Origin": "*"
            });
            res.end(zip);
            return;
          }
        }
        sendJson(res, 201, {
          message: "Solana USDC payment verified on-chain. Your n8n Pro Pack is ready to download.",
          pack: "n8n-pro",
          paidAtomic: result.amountAtomic,
          downloadToken: token,
          downloadUrl: `${baseUrl}/v1/packs/n8n-pro/download?token=${encodeURIComponent(token)}`,
          downloadJsonUrl: `${baseUrl}/v1/packs/n8n-pro/download?token=${encodeURIComponent(token)}&format=json`,
          expiresAt
        });
        return;
      }

      if (req.method === "GET" && pathname === "/v1/packs/n8n-pro/download") {
        const check = verifyDownloadToken(url.searchParams.get("token"));
        if (!check.ok) {
          sendJson(res, 403, { error: "Invalid or expired download token", reason: check.reason });
          return;
        }
        recordDownload(check.orderId);
        if (url.searchParams.get("format") === "json") {
          const bundle = buildPackJsonBundle();
          if (!bundle) {
            sendJson(res, 503, { error: "Pack files unavailable" });
            return;
          }
          sendJson(res, 200, bundle);
          return;
        }
        const zip = buildPackZip();
        if (!zip) {
          sendJson(res, 503, { error: "Pack files unavailable" });
          return;
        }
        res.writeHead(200, {
          "Content-Type": "application/zip",
          "Content-Disposition": 'attachment; filename="public-data-desk-n8n-pro-pack.zip"',
          "Content-Length": zip.length,
          "Access-Control-Allow-Origin": "*"
        });
        res.end(zip);
        return;
      }

      // Streamable-HTTP MCP endpoint (JSON-RPC 2.0)
      if (pathname === "/mcp") {
        if (req.method === "GET") {
          const accept = String(req.headers.accept || "");
          if (accept.includes("text/event-stream")) {
            res.writeHead(405, { Allow: "POST, GET, OPTIONS", "Access-Control-Allow-Origin": "*" });
            res.end();
            return;
          }
          sendJson(res, 200, mcpInfo(baseUrl));
          return;
        }
        if (req.method === "DELETE") {
          res.writeHead(200, { "Access-Control-Allow-Origin": "*" });
          res.end();
          return;
        }
        if (req.method !== "POST") {
          sendJson(res, 405, { error: "Method Not Allowed", allow: "POST" }, { Allow: "POST, GET, OPTIONS" });
          return;
        }
        let body;
        try {
          body = await readJsonBody(req, 1024 * 1024);
        } catch {
          sendJson(res, 400, { jsonrpc: "2.0", id: null, error: { code: -32700, message: "Parse error" } });
          return;
        }
        const out = await handleMcpJsonRpc(body, {
          baseUrl,
          gate: (cfg, resourceUrl, key) => checkPaidAccess(req, cfg, resourceUrl, key, baseUrl)
        });
        if (out.body === null) {
          res.writeHead(202, { "Access-Control-Allow-Origin": "*" });
          res.end();
          return;
        }
        sendJson(res, out.status, out.body, { "MCP-Protocol-Version": "2025-06-18" });
        return;
      }

      // Paid Route 1: GET /v1/insider/recent
      if (req.method === "GET" && pathname === "/v1/insider/recent") {
        const gate = await gatePaidRequest(req, res, CONFIG.endpoints.recentInsider, url.toString(), "recentInsider", baseUrl);
        if (!gate) return;
        const days = Number(url.searchParams.get("days") || 7);
        const limit = Number(url.searchParams.get("limit") || 15);
        const buysOnly = url.searchParams.get("buysOnly") === "true";
        const data = await fetchRecentForm4s({ days, limit, onlyOpenMarketBuys: buysOnly });
        sendJson(res, 200, data, gate.headers);
        return;
      }

      // Paid Route 2: GET /v1/signals/cluster-buys
      if (req.method === "GET" && pathname === "/v1/signals/cluster-buys") {
        const gate = await gatePaidRequest(req, res, CONFIG.endpoints.clusterBuys, url.toString(), "clusterBuys", baseUrl);
        if (!gate) return;
        const days = Number(url.searchParams.get("days") || 7);
        const minInsiders = Number(url.searchParams.get("minInsiders") || 1);
        const minTotalUsd = Number(url.searchParams.get("minTotalUsd") || 5000);
        const scanLimit = Number(url.searchParams.get("scanLimit") || 25);
        const data = await detectClusterBuys({ days, minInsiders, minTotalUsd, scanLimit });
        sendJson(res, 200, data, gate.headers);
        return;
      }

      // Paid Route 3: GET /v1/insider/ticker/:ticker
      const tickerInsiderMatch = pathname.match(/^\/v1\/insider\/ticker\/([A-Za-z0-9.-]+)$/);
      if (req.method === "GET" && tickerInsiderMatch) {
        const gate = await gatePaidRequest(req, res, CONFIG.endpoints.tickerInsider, url.toString(), "tickerInsider", baseUrl);
        if (!gate) return;
        const ticker = tickerInsiderMatch[1].toUpperCase();
        const limit = Number(url.searchParams.get("limit") || 10);
        const data = await fetchTickerInsiderFlow(ticker, { limit });
        if (!data) {
          sendJson(res, 404, { error: `Ticker '${ticker}' not found in SEC EDGAR company_tickers.json` }, gate.headers);
          return;
        }
        sendJson(res, 200, data, gate.headers);
        return;
      }

      // Paid Route 4: GET /v1/filings/events/:ticker
      const eventsMatch = pathname.match(/^\/v1\/filings\/events\/([A-Za-z0-9.-]+)$/);
      if (req.method === "GET" && eventsMatch) {
        const gate = await gatePaidRequest(req, res, CONFIG.endpoints.materialEvents, url.toString(), "materialEvents", baseUrl);
        if (!gate) return;
        const ticker = eventsMatch[1].toUpperCase();
        const limit = Number(url.searchParams.get("limit") || 20);
        const data = await fetchTickerMaterialEvents(ticker, { limit });
        if (!data) {
          sendJson(res, 404, { error: `Ticker '${ticker}' not found in SEC EDGAR` }, gate.headers);
          return;
        }
        sendJson(res, 200, data, gate.headers);
        return;
      }

      // Paid Route 5: GET /v1/bundle/company-intel/:ticker
      const bundleMatch = pathname.match(/^\/v1\/bundle\/company-intel\/([A-Za-z0-9.-]+)$/);
      if (req.method === "GET" && bundleMatch) {
        const gate = await gatePaidRequest(req, res, CONFIG.endpoints.companyIntelBundle, url.toString(), "companyIntelBundle", baseUrl);
        if (!gate) return;
        const ticker = bundleMatch[1].toUpperCase();
        const data = await fetchCompanyIntelBundle(ticker);
        if (!data) {
          sendJson(res, 404, { error: `Ticker '${ticker}' not found in SEC EDGAR` }, gate.headers);
          return;
        }
        sendJson(res, 200, data, gate.headers);
        return;
      }

      sendJson(res, 404, { error: "Not Found", docs: `${baseUrl}/` });
    } catch (err) {
      sendJson(res, 500, { error: "Internal Server Error", message: err?.message || String(err) });
    }
  });
}

// Direct CLI execution
if (import.meta.url === `file://${process.argv[1]}`) {
  const server = createFilingPulseServer();
  server.listen(CONFIG.port, CONFIG.host, () => {
    console.log(`[FilingPulse] listening on http://${CONFIG.host}:${CONFIG.port}`);
  });
}
