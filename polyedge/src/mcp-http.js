/**
 * PolyEdge Streamable-HTTP MCP endpoint (JSON-RPC 2.0) at POST /mcp. Stateless.
 * Paid tools use the same rails as the REST API: X-API-Key / Authorization: Bearer, or x402 PAYMENT-SIGNATURE / X-PAYMENT.
 */
import { CONFIG } from "./config.js";
import { buildSnapshot, freeSample, fullArbs, fullMovers, marketEdge } from "./polymarket.js";

export const MCP_PROTOCOL_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"];

export const MCP_TOOLS = [
  {
    name: "get_free_polymarket_snapshot",
    description: "FREE: live Polymarket snapshot with top 24h volume leaders, biggest 24h probability movers, volume spikes, and the top 3 live arbitrage/mispricing opportunities. No payment needed.",
    inputSchema: { type: "object", properties: {} },
    paid: null
  },
  {
    name: "get_live_arbs",
    description: "Full live Polymarket arbitrage & mispricing scan: neg-risk multi-outcome baskets priced from real CLOB order books (sum of YES asks/bids, depth, taker fees, net edge) plus high-volume wide-spread markets. Paid: $0.02/call via x402 Solana USDC, or PolyEdge Pro X-API-Key.",
    inputSchema: {
      type: "object",
      properties: {
        limit: { type: "number", description: "Max opportunities to return (1-500, default 100)" },
        kind: { type: "string", description: "Filter: buy_all_yes_arb, sell_all_yes_arb, gross_arb_eaten_by_fees, mid_sum_deviation, incomplete_set_discount, illiquid_mid_distortion, wide_spread" }
      }
    },
    paid: "arbs"
  },
  {
    name: "get_volume_movers",
    description: "Polymarket 24h biggest probability movers, 24h volume leaders and volume-spike markets. Paid: $0.01/call via x402 Solana USDC, or PolyEdge Pro X-API-Key.",
    inputSchema: { type: "object", properties: { limit: { type: "number", description: "Max rows per list (1-200, default 50)" } } },
    paid: "movers"
  },
  {
    name: "get_market_edge",
    description: "Edge report for one Polymarket market or event slug: live order book depth, spread, 24h/1w price change, and event-level multi-outcome basket pricing. Paid: $0.01/call via x402 Solana USDC, or PolyEdge Pro X-API-Key.",
    inputSchema: { type: "object", required: ["slug"], properties: { slug: { type: "string", description: "Polymarket market slug or event slug" } } },
    paid: "marketEdge"
  }
];

function publicTools() { return MCP_TOOLS.map(({ paid, ...t }) => t); }
function textResult(obj, isError = false) { return { content: [{ type: "text", text: JSON.stringify(obj, null, 2) }], isError }; }

async function runTool(name, args, ctx) {
  const tool = MCP_TOOLS.find((t) => t.name === name);
  if (!tool) return { rpcError: { code: -32602, message: `Unknown tool: ${name}` } };
  const a = args || {};
  if (tool.paid) {
    const ep = CONFIG.endpoints[tool.paid];
    const gate = await ctx.gate(ep, `${ctx.baseUrl}${ep.path}`, tool.paid);
    if (!gate.ok) {
      return {
        result: {
          ...textResult({
            error: "Payment Required",
            message: `This tool is paid (${ep.priceUsd} per call). Pay via x402 (PAYMENT-SIGNATURE / X-PAYMENT header on the MCP request) or pass X-API-Key / Authorization: Bearer pe_live_... . Get a Pro key at ${ctx.baseUrl}/#pro.`,
            paymentRequired: gate.body
          }, true),
          _meta: { "x402/paymentRequired": gate.body }
        }
      };
    }
  }
  const snap = await buildSnapshot();
  if (name === "get_free_polymarket_snapshot") return { result: textResult(freeSample(snap)) };
  if (name === "get_live_arbs") return { result: textResult(fullArbs(snap, { limit: Number(a.limit || 100), kind: a.kind ? String(a.kind) : null })) };
  if (name === "get_volume_movers") return { result: textResult(fullMovers(snap, { limit: Number(a.limit || 50) })) };
  if (name === "get_market_edge") {
    if (!a.slug) return { result: textResult({ error: "Missing 'slug' argument" }, true) };
    const data = await marketEdge(snap, a.slug);
    if (!data) return { result: textResult({ error: `No Polymarket market or event found for slug '${a.slug}'` }, true) };
    return { result: textResult(data) };
  }
  return { rpcError: { code: -32602, message: `Unknown tool: ${name}` } };
}

async function handleOne(msg, ctx) {
  if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0" || typeof msg.method !== "string") {
    if (msg && (msg.result !== undefined || msg.error !== undefined) && msg.method === undefined) return null;
    return { jsonrpc: "2.0", id: msg?.id ?? null, error: { code: -32600, message: "Invalid Request" } };
  }
  const { id, method, params } = msg;
  if (id === undefined || id === null) return null;
  try {
    if (method === "initialize") {
      const requested = params?.protocolVersion;
      const protocolVersion = MCP_PROTOCOL_VERSIONS.includes(requested) ? requested : MCP_PROTOCOL_VERSIONS[0];
      return {
        jsonrpc: "2.0", id,
        result: {
          protocolVersion,
          capabilities: { tools: { listChanged: false } },
          serverInfo: { name: "polyedge-mcp", title: "PolyEdge Polymarket Scanner", version: "1.0.0" },
          instructions: "PolyEdge serves live Polymarket data: arbitrage/mispricing baskets, movers, volume spikes and per-market order-book edge. get_free_polymarket_snapshot is free; other tools cost $0.01-$0.02 per call via x402 Solana USDC or a PolyEdge Pro X-API-Key. Informational only, not financial advice."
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

export async function handleMcpJsonRpc(body, ctx) {
  if (Array.isArray(body)) {
    if (body.length === 0) return { status: 400, body: { jsonrpc: "2.0", id: null, error: { code: -32600, message: "Invalid Request" } } };
    const out = [];
    for (const m of body) { const r = await handleOne(m, ctx); if (r) out.push(r); }
    return out.length ? { status: 200, body: out } : { status: 202, body: null };
  }
  const r = await handleOne(body, ctx);
  return r ? { status: 200, body: r } : { status: 202, body: null };
}

export function mcpInfo(baseUrl) {
  return {
    name: "polyedge-mcp",
    transport: "streamable-http",
    endpoint: `${baseUrl}/mcp`,
    protocolVersions: MCP_PROTOCOL_VERSIONS,
    tools: publicTools().map((t) => t.name),
    usage: `POST JSON-RPC 2.0 messages to ${baseUrl}/mcp with Content-Type: application/json and Accept: application/json, text/event-stream`
  };
}
