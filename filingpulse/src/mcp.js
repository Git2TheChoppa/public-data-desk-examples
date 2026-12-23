#!/usr/bin/env node
/**
 * FilingPulse MCP Server (stdio JSON-RPC 2.0)
 * Connects Claude Desktop, Cursor, OpenClaw & AI trading agents to live SEC EDGAR Form 4 & 8-K intelligence.
 */
import readline from "node:readline";

const API_URL = (process.env.FILINGPULSE_API_URL || "http://localhost:4020").replace(/\/$/, "");
const API_KEY = process.env.FILINGPULSE_API_KEY || "";

const TOOLS = [
  {
    name: "get_recent_insider_trades",
    description: "Fetch live SEC Form 4 insider buys & sells parsed directly from EDGAR XML with dollar values and C-suite roles.",
    inputSchema: {
      type: "object",
      properties: {
        days: { type: "number", description: "Lookback window in days (1-30, default 7)" },
        limit: { type: "number", description: "Max filings to return (1-40, default 15)" },
        buysOnly: { type: "boolean", description: "Only return open-market purchases (code P)" }
      }
    }
  },
  {
    name: "get_ticker_insider_flow",
    description: "Get recent Form 4 insider trading history, net open-market USD flow, buyer/seller count, and accumulation sentiment for a US stock ticker.",
    inputSchema: {
      type: "object",
      required: ["ticker"],
      properties: {
        ticker: { type: "string", description: "US stock ticker symbol (e.g. AAPL, NVDA, GAIA)" },
        limit: { type: "number", description: "Max recent Form 4 filings to analyze (1-20, default 10)" }
      }
    }
  },
  {
    name: "get_cluster_buys",
    description: "Scan recent SEC Form 4 filings for high-conviction open-market insider cluster buys ranked by Conviction Score (0-100).",
    inputSchema: {
      type: "object",
      properties: {
        days: { type: "number", description: "Lookback window in days (default 7)" },
        minInsiders: { type: "number", description: "Minimum distinct insiders buying (default 1, set 2 for strict multi-insider clusters)" },
        minTotalUsd: { type: "number", description: "Minimum open-market purchase USD (default 5000)" }
      }
    }
  },
  {
    name: "get_material_events",
    description: "Fetch decoded SEC 8-K material events, SC 13D/13G activist stakes, and S-3/424B5 dilution alerts for a ticker.",
    inputSchema: {
      type: "object",
      required: ["ticker"],
      properties: {
        ticker: { type: "string", description: "US stock ticker symbol" },
        limit: { type: "number", description: "Max events to return (default 20)" }
      }
    }
  },
  {
    name: "get_company_intel_bundle",
    description: "Fetch a complete AI-agent company intelligence dossier: profile + Form 4 insider flow + 8-K/13D catalysts in one call.",
    inputSchema: {
      type: "object",
      required: ["ticker"],
      properties: {
        ticker: { type: "string", description: "US stock ticker symbol" }
      }
    }
  }
];

async function callFilingPulse(path) {
  const headers = { Accept: "application/json" };
  if (API_KEY) headers["X-API-Key"] = API_KEY;
  const res = await fetch(`${API_URL}${path}`, { headers });
  const text = await res.text();
  let json;
  try {
    json = JSON.parse(text);
  } catch {
    json = { raw: text };
  }
  return { status: res.status, data: json };
}

async function handleToolCall(name, args = {}) {
  let endpoint = "";
  if (name === "get_recent_insider_trades") {
    const q = new URLSearchParams();
    if (args.days) q.set("days", String(args.days));
    if (args.limit) q.set("limit", String(args.limit));
    if (args.buysOnly) q.set("buysOnly", "true");
    endpoint = `/v1/insider/recent?${q.toString()}`;
  } else if (name === "get_ticker_insider_flow") {
    const t = encodeURIComponent(String(args.ticker || "").toUpperCase());
    const q = args.limit ? `?limit=${Number(args.limit)}` : "";
    endpoint = `/v1/insider/ticker/${t}${q}`;
  } else if (name === "get_cluster_buys") {
    const q = new URLSearchParams();
    if (args.days) q.set("days", String(args.days));
    if (args.minInsiders) q.set("minInsiders", String(args.minInsiders));
    if (args.minTotalUsd !== undefined) q.set("minTotalUsd", String(args.minTotalUsd));
    endpoint = `/v1/signals/cluster-buys?${q.toString()}`;
  } else if (name === "get_material_events") {
    const t = encodeURIComponent(String(args.ticker || "").toUpperCase());
    const q = args.limit ? `?limit=${Number(args.limit)}` : "";
    endpoint = `/v1/filings/events/${t}${q}`;
  } else if (name === "get_company_intel_bundle") {
    const t = encodeURIComponent(String(args.ticker || "").toUpperCase());
    endpoint = `/v1/bundle/company-intel/${t}`;
  } else {
    throw new Error(`Unknown tool: ${name}`);
  }

  const out = await callFilingPulse(endpoint);
  return {
    content: [{ type: "text", text: JSON.stringify(out, null, 2) }],
    isError: out.status >= 400
  };
}

function send(msg) {
  process.stdout.write(JSON.stringify(msg) + "\n");
}

const rl = readline.createInterface({ input: process.stdin, terminal: false });
rl.on("line", async (line) => {
  const trimmed = line.trim();
  if (!trimmed) return;
  let req;
  try {
    req = JSON.parse(trimmed);
  } catch {
    return;
  }
  const { id, method, params } = req;
  try {
    if (method === "initialize") {
      send({
        jsonrpc: "2.0",
        id,
        result: {
          protocolVersion: "2024-11-05",
          capabilities: { tools: {} },
          serverInfo: { name: "filingpulse-mcp", version: "1.0.0" }
        }
      });
    } else if (method === "notifications/initialized") {
      // No response required for notifications
    } else if (method === "tools/list") {
      send({ jsonrpc: "2.0", id, result: { tools: TOOLS } });
    } else if (method === "tools/call") {
      const result = await handleToolCall(params?.name, params?.arguments || {});
      send({ jsonrpc: "2.0", id, result });
    } else if (id !== undefined) {
      send({ jsonrpc: "2.0", id, error: { code: -32601, message: `Method not found: ${method}` } });
    }
  } catch (err) {
    if (id !== undefined) {
      send({ jsonrpc: "2.0", id, error: { code: -32000, message: err?.message || String(err) } });
    }
  }
});
