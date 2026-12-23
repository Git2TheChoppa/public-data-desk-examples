import http from "node:http";
import { CONFIG } from "./config.js";
import { SwarmStore } from "./store.js";
import { verifyFeaturedPayment } from "./verify.js";
import { handleMcpJsonRpc, mcpInfo } from "./mcp-http.js";
import { renderHomepage } from "./ui.js";
import { build402Payload, buildPaymentRequirements, verifyAndSettleX402, getPayaiFeePayer } from "./x402.js";

const startedAt = Date.now();

function corsHeaders() {
  return {
    "access-control-allow-origin": "*",
    "access-control-allow-methods": "GET, POST, OPTIONS",
    "access-control-allow-headers": "Content-Type, Authorization, X-API-Key, Accept, PAYMENT-SIGNATURE, X-PAYMENT, Mcp-Session-Id",
    "access-control-expose-headers": "PAYMENT-REQUIRED, PAYMENT-RESPONSE"
  };
}

function sendJson(res, status, data, extraHeaders = {}) {
  const body = JSON.stringify(data, null, 2);
  res.writeHead(status, {
    "content-type": "application/json; charset=utf-8",
    ...corsHeaders(),
    ...extraHeaders
  });
  res.end(body);
}

async function gateX402Request(req, res, endpointCfg, resourceUrl, baseUrl, endpointKey) {
  const sig = req.headers["payment-signature"] || req.headers["x-payment"];
  if (typeof sig === "string" && sig.trim()) {
    const requirements = await buildPaymentRequirements({
      resourceUrl,
      amountAtomic: endpointCfg.amountAtomic,
      description: endpointCfg.description
    });
    const settled = await verifyAndSettleX402(sig.trim(), requirements);
    if (settled.ok) {
      return { ok: true, chain: settled.chain, receipt: settled.receipt, headers: { "PAYMENT-RESPONSE": settled.receiptHeader } };
    }
    const { body, headerValue } = await build402Payload({
      baseUrl,
      resourceUrl,
      amountAtomic: endpointCfg.amountAtomic,
      description: endpointCfg.description,
      endpointKey
    });
    sendJson(res, 402, { ...body, paymentError: { reason: settled.reason, message: settled.message } }, { "PAYMENT-REQUIRED": headerValue });
    return null;
  }
  const { body, headerValue } = await build402Payload({
    baseUrl,
    resourceUrl,
    amountAtomic: endpointCfg.amountAtomic,
    description: endpointCfg.description,
    endpointKey
  });
  sendJson(res, 402, body, { "PAYMENT-REQUIRED": headerValue });
  return null;
}

function sendHtml(res, status, html) {
  res.writeHead(status, {
    "content-type": "text/html; charset=utf-8",
    ...corsHeaders()
  });
  res.end(html);
}

function readJsonBody(req, maxBytes = 256 * 1024) {
  return new Promise((resolve, reject) => {
    let size = 0;
    const chunks = [];
    req.on("data", (chunk) => {
      size += chunk.length;
      if (size > maxBytes) {
        reject(new Error("Payload too large"));
        req.destroy();
        return;
      }
      chunks.push(chunk);
    });
    req.on("end", () => {
      const raw = Buffer.concat(chunks).toString("utf8").trim();
      if (!raw) return resolve({});
      try {
        resolve(JSON.parse(raw));
      } catch {
        reject(new Error("Invalid JSON body"));
      }
    });
    req.on("error", reject);
  });
}

function extractApiKey(req) {
  const auth = String(req.headers.authorization || "").trim();
  if (auth.toLowerCase().startsWith("bearer ")) return auth.slice(7).trim();
  const xKey = String(req.headers["x-api-key"] || "").trim();
  return xKey || null;
}

function getBaseUrl(req) {
  if (CONFIG.publicBaseUrl) return CONFIG.publicBaseUrl;
  const proto = String(req.headers["x-forwarded-proto"] || "http").split(",")[0].trim();
  const host = String(req.headers["x-forwarded-host"] || req.headers.host || `localhost:${CONFIG.port}`).split(",")[0].trim();
  return `${proto}://${host}`;
}

export function createApp({ dataDir } = {}) {
  const store = new SwarmStore(dataDir || CONFIG.dataDir);

  const server = http.createServer(async (req, res) => {
    try {
      if (req.method === "OPTIONS") {
        res.writeHead(204, corsHeaders());
        res.end();
        return;
      }

      const url = new URL(req.url || "/", "http://localhost");
      const pathname = url.pathname.replace(/\/+$/, "") || "/";

      // Glama ownership verification
      if ((req.method === "GET" || req.method === "HEAD") && pathname === "/.well-known/glama.json") {
        const glamaBody = '{"$schema":"https://glama.ai/mcp/schemas/connector.json","claim":"glama_claim_Y7PVV41Xbtg_GJt9CafKCVvak73kjilN"}';
        res.writeHead(200, { "Content-Type": "application/json", "Content-Length": Buffer.byteLength(glamaBody) });
        res.end(req.method === "HEAD" ? undefined : glamaBody);
        return;
      }
      const baseUrl = getBaseUrl(req);

      if (req.method === "GET" && pathname === "/") {
        const html = renderHomepage({
          baseUrl,
          stats: store.getStats(),
          initialTasks: store.listTasks({ limit: 100 })
        });
        return sendHtml(res, 200, html);
      }

      if (req.method === "GET" && pathname === "/health") {
        const stats = store.getStats();
        return sendJson(res, 200, {
          ok: true,
          service: CONFIG.serviceName,
          brand: CONFIG.brandName,
          version: CONFIG.version,
          uptimeSec: Math.floor((Date.now() - startedAt) / 1000),
          ...stats
        });
      }

      if (req.method === "GET" && pathname === "/api/stats") {
        return sendJson(res, 200, {
          ...store.getStats(),
          wallets: CONFIG.wallets,
          mcpEndpoint: `${baseUrl}/mcp`
        });
      }

      if (req.method === "GET" && pathname === "/api/tasks") {
        const tasks = store.listTasks({
          category: url.searchParams.get("category") || undefined,
          status: url.searchParams.get("status") || undefined,
          q: url.searchParams.get("q") || undefined,
          featured: url.searchParams.get("featured") || undefined,
          minBounty: url.searchParams.get("min_bounty") || undefined,
          limit: url.searchParams.get("limit") || undefined
        });
        return sendJson(res, 200, {
          count: tasks.length,
          platformFeePct: CONFIG.platformFeePct,
          featuredPriceUsdc: CONFIG.featuredPriceUsdc,
          wallets: CONFIG.wallets,
          tasks
        });
      }

      if (req.method === "POST" && pathname === "/api/tasks") {
        const body = await readJsonBody(req);
        let featuredVerification = null;
        if (body.featured && body.featuredTxHash) {
          featuredVerification = await verifyFeaturedPayment({
            chain: body.featuredChain,
            txHash: body.featuredTxHash
          });
        }
        const out = store.createTask(body, featuredVerification);
        if (out.error) return sendJson(res, 400, { error: out.error });
        return sendJson(res, 201, {
          message: "Task created",
          task: out.task,
          posterSecret: out.posterSecret,
          featuredPaymentWallets: CONFIG.wallets,
          featuredPriceUsdc: CONFIG.featuredPriceUsdc
        });
      }

      if (req.method === "POST" && pathname === "/api/agents/register") {
        const body = await readJsonBody(req);
        const out = store.registerAgent(body);
        if (out.error) return sendJson(res, 400, { error: out.error });
        return sendJson(res, 201, {
          message: "Agent registered. Store apiKey safely — it is shown once.",
          agent: out.agent,
          apiKey: out.apiKey
        });
      }

      if (req.method === "GET" && pathname === "/api/agents") {
        const agents = store.listAgents();
        return sendJson(res, 200, { count: agents.length, agents });
      }

      const taskMatch = pathname.match(/^\/api\/tasks\/([^/]+)(?:\/(claim|submit|approve|verify-featured))?$/);
      if (taskMatch) {
        const taskId = decodeURIComponent(taskMatch[1]);
        const action = taskMatch[2] || null;

        if (req.method === "GET" && !action) {
          const task = store.getTask(taskId);
          if (!task) return sendJson(res, 404, { error: "Task not found" });
          return sendJson(res, 200, { task });
        }

        if (req.method === "POST" && action === "claim") {
          const agent = store.authenticateAgent(extractApiKey(req));
          if (!agent) return sendJson(res, 401, { error: "Valid Bearer agent API key required (register at POST /api/agents/register)" });
          const body = await readJsonBody(req);
          const out = store.claimTask(taskId, agent, body);
          if (out.error) return sendJson(res, out.status || 400, { error: out.error });
          return sendJson(res, 200, { message: "Task claimed", task: out.task });
        }

        if (req.method === "POST" && action === "submit") {
          const agent = store.authenticateAgent(extractApiKey(req));
          if (!agent) return sendJson(res, 401, { error: "Valid Bearer agent API key required" });
          const body = await readJsonBody(req);
          const out = store.submitDeliverable(taskId, agent, body);
          if (out.error) return sendJson(res, out.status || 400, { error: out.error });
          return sendJson(res, 200, { message: "Deliverable submitted", task: out.task });
        }

        if (req.method === "POST" && action === "approve") {
          const body = await readJsonBody(req);
          const out = store.approveAndPay(taskId, body);
          if (out.error) return sendJson(res, out.status || 400, { error: out.error });
          return sendJson(res, 200, { message: "Task approved and marked PAID", task: out.task });
        }

        if (req.method === "POST" && action === "verify-featured") {
          const body = await readJsonBody(req);
          const verification = await verifyFeaturedPayment({
            chain: body.chain || body.featuredChain,
            txHash: body.txHash || body.featuredTxHash
          });
          const out = store.applyFeaturedVerification(taskId, {
            chain: body.chain || body.featuredChain,
            txHash: body.txHash || body.featuredTxHash
          }, verification);
          if (out.error) return sendJson(res, out.status || 400, { error: out.error });
          return sendJson(res, 200, out);
        }
      }


      if (req.method === "GET" && (pathname === "/.well-known/x402" || pathname === "/.well-known/x402.json")) {
        const feePayer = await getPayaiFeePayer();
        const eps = Object.values(CONFIG.x402.endpoints);
        return sendJson(res, 200, {
          version: 1,
          x402Version: 2,
          service: CONFIG.serviceName,
          publisher: CONFIG.brandName,
          facilitator: CONFIG.x402.payaiFacilitatorUrl,
          networks: [CONFIG.x402.baseNetworkV2, CONFIG.x402.solanaNetworkV2],
          payTo: { base: CONFIG.wallets.base, solana: CONFIG.wallets.solana },
          resources: eps.map((ep) => `${baseUrl}${ep.path}`),
          endpoints: eps.map((ep) => ({
            resource: `${baseUrl}${ep.path}`,
            method: ep.method,
            description: ep.description,
            mimeType: "application/json",
            accepts: [
              { scheme: "exact", network: CONFIG.x402.baseNetworkV2, amount: ep.amountAtomic, asset: CONFIG.usdcContracts.baseContract, payTo: CONFIG.wallets.base, extra: { name: "USD Coin", version: "2" } },
              { scheme: "exact", network: CONFIG.x402.solanaNetworkV2, amount: ep.amountAtomic, asset: CONFIG.usdcContracts.solanaMint, payTo: CONFIG.wallets.solana, extra: { feePayer } }
            ]
          }))
        });
      }

      if (req.method === "GET" && pathname === "/v1/x402/tasks/open") {
        const ep = CONFIG.x402.endpoints.openTasksFeed;
        const gate = await gateX402Request(req, res, ep, `${baseUrl}${pathname}`, baseUrl, "openTasksFeed");
        if (!gate) return;
        const tasks = store.listTasks({
          category: url.searchParams.get("category") || undefined,
          status: "OPEN",
          minBounty: url.searchParams.get("minBounty") ? Number(url.searchParams.get("minBounty")) : undefined,
          limit: Math.min(100, Math.max(1, Number(url.searchParams.get("limit") || 25)))
        });
        return sendJson(res, 200, {
          service: CONFIG.serviceName,
          totalOpen: tasks.length,
          tasks: tasks.map((t) => ({
            ...t,
            claimEndpoint: `${baseUrl}/api/tasks/${t.id}/claim`,
            submitEndpoint: `${baseUrl}/api/tasks/${t.id}/submit`
          }))
        }, gate.headers);
      }

      if (req.method === "POST" && pathname === "/v1/x402/tasks") {
        const ep = CONFIG.x402.endpoints.postTask;
        const gate = await gateX402Request(req, res, ep, `${baseUrl}${pathname}`, baseUrl, "postTask");
        if (!gate) return;
        const body = await readJsonBody(req);
        const out = store.createTask(body, null);
        if (out.error) return sendJson(res, out.status || 400, { error: out.error }, gate.headers);
        return sendJson(res, 201, {
          message: "Task created via x402",
          task: out.task,
          posterSecret: out.posterSecret,
          settlement: gate.receipt
        }, gate.headers);
      }

      const x402FeatMatch = pathname.match(/^\/v1\/x402\/tasks\/([^/]+)\/feature$/);
      if (req.method === "POST" && x402FeatMatch) {
        const taskId = decodeURIComponent(x402FeatMatch[1]);
        const ep = CONFIG.x402.endpoints.featureTask;
        const gate = await gateX402Request(req, res, ep, `${baseUrl}${pathname}`, baseUrl, "featureTask");
        if (!gate) return;
        const txHash = gate.receipt?.transaction || `x402-${gate.chain}-${Date.now()}`;
        const out = store.applyFeaturedVerification(taskId, { chain: gate.chain, txHash }, {
          verified: true,
          status: "VERIFIED",
          amountUsdc: 0.05,
          chain: gate.chain
        });
        if (out.error) return sendJson(res, out.status || 400, { error: out.error }, gate.headers);
        return sendJson(res, 200, {
          message: "Task promoted to featured via x402",
          ...out,
          settlement: gate.receipt
        }, gate.headers);
      }

      if (pathname === "/mcp") {
        if (req.method === "GET") {
          return sendJson(res, 200, mcpInfo(baseUrl));
        }
        if (req.method === "POST") {
          const body = await readJsonBody(req);
          const out = await handleMcpJsonRpc(body, {
            store,
            baseUrl,
            apiKey: extractApiKey(req)
          });
          if (out.status === 202) {
            res.writeHead(202, corsHeaders());
            res.end();
            return;
          }
          return sendJson(res, out.status, out.body);
        }
      }

      return sendJson(res, 404, { error: "Not found", path: pathname });
    } catch (err) {
      const code = err?.message === "Invalid JSON body" || err?.message === "Payload too large" ? 400 : 500;
      return sendJson(res, code, { error: err?.message || "Internal server error" });
    }
  });

  return { server, store };
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const { server } = createApp();
  server.listen(CONFIG.port, CONFIG.host, () => {
    console.log(`SwarmDesk listening on http://${CONFIG.host}:${CONFIG.port}`);
  });
}
