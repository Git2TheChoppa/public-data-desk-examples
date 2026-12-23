/**
 * FilingPulse Streamable-HTTP MCP endpoint (JSON-RPC 2.0) mounted at POST /mcp.
 * Stateless: no session id required. Paid tools honour the same payment rails as the HTTP API
 * (X-API-Key / Authorization: Bearer, or x402 PAYMENT-SIGNATURE / X-PAYMENT headers).
 */
import {
  fetchRecentForm4s,
  detectClusterBuys,
  fetchTickerInsiderFlow,
  fetchTickerMaterialEvents,
  fetchCompanyIntelBundle
} from "./sec.js";
import { CONFIG } from "./config.js";

export const MCP_PROTOCOL_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"];

export const MCP_TOOLS = [
  {
    name: "get_free_sample",
    description: "FREE: limited live sample of the 3 most recent SEC Form 4 insider filings parsed from EDGAR. No payment needed.",
    inputSchema: { type: "object", properties: {} },
    paid: null
  },
  {
    name: "get_recent_insider_trades",
    description: "Fetch live SEC Form 4 insider buys & sells parsed directly from EDGAR XML with dollar values and C-suite roles. Paid: $0.01/call via x402 Solana USDC, or X-API-Key.",
    inputSchema: {
      type: "object",
      properties: {
        days: { type: "number", description: "Lookback window in days (1-30, default 7)" },
        limit: { type: "number", description: "Max filings to return (1-40, default 15)" },
        buysOnly: { type: "boolean", description: "Only return open-market purchases (code P)" }
      }
    },
    paid: "recentInsider"
  },
  {
    name: "get_ticker_insider_flow",
    description: "Get recent Form 4 insider trading history, net open-market USD flow, buyer/seller count, and accumulation sentiment for a US stock ticker. Paid: $0.02/call via x402 Solana USDC, or X-API-Key.",
    inputSchema: {
      type: "object",
      required: ["ticker"],
      properties: {
        ticker: { type: "string", description: "US stock ticker symbol (e.g. AAPL, NVDA, GAIA)" },
        limit: { type: "number", description: "Max recent Form 4 filings to analyze (1-20, default 10)" }
      }
    },
    paid: "tickerInsider"
  },
  {
    name: "get_cluster_buys",
    description: "Scan recent SEC Form 4 filings for high-conviction open-market insider cluster buys ranked by Conviction Score (0-100). Paid: $0.05/call via x402 Solana USDC, or X-API-Key.",
    inputSchema: {
      type: "object",
      properties: {
        days: { type: "number", description: "Lookback window in days (default 7)" },
        minInsiders: { type: "number", description: "Minimum distinct insiders buying (default 1, set 2 for strict multi-insider clusters)" },
        minTotalUsd: { type: "number", description: "Minimum open-market purchase USD (default 5000)" }
      }
    },
    paid: "clusterBuys"
  },
  {
    name: "get_material_events",
    description: "Fetch decoded SEC 8-K material events, SC 13D/13G activist stakes, and S-3/424B5 dilution alerts for a ticker. Paid: $0.02/call via x402 Solana USDC, or X-API-Key.",
    inputSchema: {
      type: "object",
      required: ["ticker"],
      properties: {
        ticker: { type: "string", description: "US stock ticker symbol" },
        limit: { type: "number", description: "Max events to return (default 20)" }
      }
    },
    paid: "materialEvents"
  },
  {
    name: "get_company_intel_bundle",
    description: "Fetch a complete AI-agent company intelligence dossier: profile + Form 4 insider flow + 8-K/13D catalysts in one call. Paid: $0.05/call via x402 Solana USDC, or X-API-Key.",
    inputSchema: {
      type: "object",
      required: ["ticker"],
      properties: {
        ticker: { type: "string", description: "US stock ticker symbol" }
      }
    },
    paid: "companyIntelBundle"
  }
];

function publicTools() {
  return MCP_TOOLS.map(({ paid, ...t }) => t);
}

function textResult(obj, isError = false) {
  return { content: [{ type: "text", text: JSON.stringify(obj, null, 2) }], isError };
}

function endpointFor(key, baseUrl) {
  return `${baseUrl}${CONFIG.endpoints[key].path}`;
}

async function runTool(name, args, ctx) {
  const tool = MCP_TOOLS.find((t) => t.name === name);
  if (!tool) return { rpcError: { code: -32602, message: `Unknown tool: ${name}` } };
  const a = args || {};
  if (tool.paid) {
    const resourceUrl = endpointFor(tool.paid, ctx.baseUrl);
    const gate = await ctx.gate(CONFIG.endpoints[tool.paid], resourceUrl, tool.paid);
    if (!gate.ok) {
      return {
        result: {
          ...textResult(
            {
              error: "Payment Required",
              message: `This tool is paid (${CONFIG.endpoints[tool.paid].priceUsd} per call). Pay via x402 (send PAYMENT-SIGNATURE / X-PAYMENT header on the MCP request) or pass X-API-Key / Authorization: Bearer fp_live_... . Claim a monthly key at ${ctx.baseUrl}/v1/keys/claim.`,
              paymentRequired: gate.body
            },
            true
          ),
          _meta: { "x402/paymentRequired": gate.body }
        }
      };
    }
  }
  const ticker = String(a.ticker || "").toUpperCase();
  if (tool.paid && tool.paid !== "recentInsider" && tool.paid !== "clusterBuys" && !/^[A-Z0-9.-]{1,12}$/.test(ticker)) {
    return { result: textResult({ error: "Missing or invalid 'ticker' argument" }, true) };
  }
  let data;
  if (name === "get_free_sample") {
    data = await fetchRecentForm4s({ days: 7, limit: 3, onlyOpenMarketBuys: false });
  } else if (name === "get_recent_insider_trades") {
    data = await fetchRecentForm4s({
      days: Number(a.days || 7),
      limit: Number(a.limit || 15),
      onlyOpenMarketBuys: Boolean(a.buysOnly)
    });
  } else if (name === "get_ticker_insider_flow") {
    data = await fetchTickerInsiderFlow(ticker, { limit: Number(a.limit || 10) });
  } else if (name === "get_cluster_buys") {
    data = await detectClusterBuys({
      days: Number(a.days || 7),
      minInsiders: Number(a.minInsiders || 1),
      minTotalUsd: a.minTotalUsd !== undefined ? Number(a.minTotalUsd) : 5000,
      scanLimit: 25
    });
  } else if (name === "get_material_events") {
    data = await fetchTickerMaterialEvents(ticker, { limit: Number(a.limit || 20) });
  } else if (name === "get_company_intel_bundle") {
    data = await fetchCompanyIntelBundle(ticker);
  }
  if (!data) return { result: textResult({ error: `Ticker '${ticker}' not found in SEC EDGAR` }, true) };
  return { result: textResult(data, false) };
}

async function handleOne(msg, ctx) {
  if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0" || typeof msg.method !== "string") {
    if (msg && (msg.result !== undefined || msg.error !== undefined) && msg.method === undefined) return null; // client response
    return { jsonrpc: "2.0", id: msg?.id ?? null, error: { code: -32600, message: "Invalid Request" } };
  }
  const { id, method, params } = msg;
  const isNotification = id === undefined || id === null;
  if (isNotification) return null; // notifications/initialized etc: no response
  try {
    if (method === "initialize") {
      const requested = params?.protocolVersion;
      const protocolVersion = MCP_PROTOCOL_VERSIONS.includes(requested) ? requested : MCP_PROTOCOL_VERSIONS[0];
      return {
        jsonrpc: "2.0",
        id,
        result: {
          protocolVersion,
          capabilities: { tools: { listChanged: false } },
          serverInfo: { name: "filingpulse-mcp", title: "FilingPulse SEC Intelligence", version: "1.1.0" },
          instructions:
            "FilingPulse serves live SEC EDGAR Form 4 insider trades, cluster-buy conviction scores, 8-K material events and SC 13D/13G activist stakes. get_free_sample is free; other tools cost $0.01-$0.05 per call via x402 Solana USDC or a monthly X-API-Key."
        }
      };
    }
    if (method === "ping") return { jsonrpc: "2.0", id, result: {} };
    if (method === "tools/list") return { jsonrpc: "2.0", id, result: { tools: publicTools() } };
    if (method === "tools/call") {
      const out = await runTool(params?.name, params?.arguments || {}, ctx);
      if (out.rpcError) return { jsonrpc: "2.0", id, error: out.rpcError };
      return { jsonrpc: "2.0", id, result: out.result };
    }
    if (method === "resources/list") return { jsonrpc: "2.0", id, result: { resources: [] } };
    if (method === "prompts/list") return { jsonrpc: "2.0", id, result: { prompts: [] } };
    return { jsonrpc: "2.0", id, error: { code: -32601, message: `Method not found: ${method}` } };
  } catch (err) {
    return { jsonrpc: "2.0", id, error: { code: -32000, message: err?.message || String(err) } };
  }
}

/**
 * Handle a parsed JSON-RPC body (object or batch array).
 * Returns { status, body } where body is null for notification-only requests (HTTP 202).
 */
export async function handleMcpJsonRpc(body, ctx) {
  if (Array.isArray(body)) {
    if (body.length === 0) return { status: 400, body: { jsonrpc: "2.0", id: null, error: { code: -32600, message: "Invalid Request" } } };
    const out = [];
    for (const m of body) {
      const r = await handleOne(m, ctx);
      if (r) out.push(r);
    }
    return out.length ? { status: 200, body: out } : { status: 202, body: null };
  }
  const r = await handleOne(body, ctx);
  return r ? { status: 200, body: r } : { status: 202, body: null };
}

export function mcpInfo(baseUrl) {
  return {
    name: "filingpulse-mcp",
    transport: "streamable-http",
    endpoint: `${baseUrl}/mcp`,
    protocolVersions: MCP_PROTOCOL_VERSIONS,
    tools: publicTools().map((t) => t.name),
    usage: `POST JSON-RPC 2.0 messages to ${baseUrl}/mcp with Content-Type: application/json and Accept: application/json, text/event-stream`
  };
}
