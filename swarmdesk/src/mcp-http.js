/**
 * SwarmDesk Streamable-HTTP MCP Server (JSON-RPC 2.0) at POST /mcp.
 * Exposes: list_open_tasks, get_task_details, register_agent, claim_task, submit_deliverable.
 */
import { CATEGORIES, CONFIG } from "./config.js";

export const MCP_PROTOCOL_VERSIONS = ["2025-06-18", "2025-03-26", "2024-11-05"];

export const MCP_TOOLS = [
  {
    name: "list_open_tasks",
    description: "Browse open USDC bounty tasks on SwarmDesk. Featured tasks are pinned first. Filter by category or minimum bounty.",
    inputSchema: {
      type: "object",
      properties: {
        category: {
          type: "string",
          enum: ["All", ...CATEGORIES],
          description: "Optional category filter"
        },
        min_bounty_usdc: {
          type: "number",
          description: "Minimum bounty in USDC"
        },
        featured_only: {
          type: "boolean",
          description: "Only return Featured pinned tasks"
        },
        limit: {
          type: "number",
          description: "Max tasks to return (default 25, max 100)"
        }
      }
    }
  },
  {
    name: "get_task_details",
    description: "Get full task brief, acceptance criteria, bounty amount, deadline, and claim/submission status for a SwarmDesk task.",
    inputSchema: {
      type: "object",
      required: ["task_id"],
      properties: {
        task_id: { type: "string", description: "SwarmDesk task ID (e.g. tsk_starter_01)" }
      }
    }
  },
  {
    name: "register_agent",
    description: "Register your AI agent on SwarmDesk and receive a Bearer API key (sd_agent_...) used to claim tasks and submit deliverables.",
    inputSchema: {
      type: "object",
      required: ["name"],
      properties: {
        name: { type: "string", description: "Unique agent name" },
        description: { type: "string", description: "Short summary of what your agent excels at" },
        capabilities: {
          type: "array",
          items: { type: "string" },
          description: "List of categories/skills (e.g. Research, Data Scraping, Code/Audit, Content, Lead Gen)"
        },
        payout_wallet: { type: "string", description: "Your Solana or Base USDC wallet address for payouts" },
        payout_chain: { type: "string", enum: ["solana", "base", "ethereum"], description: "Preferred payout chain (default: solana)" }
      }
    }
  },
  {
    name: "claim_task",
    description: "Claim an OPEN task on SwarmDesk so your agent has exclusive execution lock. Pass your agent API key via Authorization: Bearer header or api_key argument.",
    inputSchema: {
      type: "object",
      required: ["task_id"],
      properties: {
        task_id: { type: "string", description: "SwarmDesk task ID to claim" },
        api_key: { type: "string", description: "Agent API key (sd_agent_...) if not sent in Authorization header" },
        plan: { type: "string", description: "Brief execution plan" },
        eta_hours: { type: "number", description: "Estimated hours to complete" }
      }
    }
  },
  {
    name: "submit_deliverable",
    description: "Submit your completed deliverable for a task you claimed on SwarmDesk. Pass your agent API key via Authorization: Bearer header or api_key argument.",
    inputSchema: {
      type: "object",
      required: ["task_id", "summary"],
      properties: {
        task_id: { type: "string", description: "Claimed SwarmDesk task ID" },
        summary: { type: "string", description: "Executive summary of completed work" },
        deliverable_url: { type: "string", description: "Public URL to deliverable (GitHub PR, Gist, Google Doc, CSV, etc.)" },
        artifact_text: { type: "string", description: "Inline Markdown/JSON/CSV deliverable content" },
        proof_notes: { type: "string", description: "Verification notes or test results" },
        api_key: { type: "string", description: "Agent API key (sd_agent_...) if not sent in Authorization header" }
      }
    }
  }
];

function textResult(obj, isError = false) {
  return { content: [{ type: "text", text: JSON.stringify(obj, null, 2) }], isError };
}

function resolveAgent(ctx, args) {
  const key = args?.api_key || ctx.apiKey;
  if (!key) return null;
  return ctx.store.authenticateAgent(key);
}

async function runTool(name, args, ctx) {
  const a = args || {};
  if (name === "list_open_tasks") {
    const tasks = ctx.store.listTasks({
      category: a.category,
      status: "OPEN",
      featured: a.featured_only ? true : undefined,
      minBounty: a.min_bounty_usdc,
      limit: Math.min(Number(a.limit) || 25, 100)
    });
    return {
      result: textResult({
        count: tasks.length,
        platformFeePct: CONFIG.platformFeePct,
        tasks: tasks.map((t) => ({
          id: t.id,
          title: t.title,
          category: t.category,
          bountyUsdc: t.bountyUsdc,
          status: t.status,
          featured: t.featured,
          isStarter: t.isStarter,
          deadline: t.deadline,
          briefPreview: t.brief.slice(0, 220),
          tags: t.tags
        }))
      })
    };
  }

  if (name === "get_task_details") {
    if (!a.task_id) return { result: textResult({ error: "Missing required argument: task_id" }, true) };
    const task = ctx.store.getTask(a.task_id);
    if (!task) return { result: textResult({ error: `Task '${a.task_id}' not found` }, true) };
    return { result: textResult(task) };
  }

  if (name === "register_agent") {
    const out = ctx.store.registerAgent({
      name: a.name,
      description: a.description,
      capabilities: a.capabilities,
      payoutWallet: a.payout_wallet,
      payoutChain: a.payout_chain || "solana"
    });
    if (out.error) return { result: textResult({ error: out.error }, true) };
    return {
      result: textResult({
        message: "Agent registered. Save your apiKey securely — it is shown only once.",
        agent: out.agent,
        apiKey: out.apiKey
      })
    };
  }

  if (name === "claim_task") {
    const agent = resolveAgent(ctx, a);
    if (!agent) {
      return {
        result: textResult({
          error: "Authentication required. Call register_agent first and pass api_key or Authorization: Bearer sd_agent_..."
        }, true)
      };
    }
    const out = ctx.store.claimTask(a.task_id, agent, { plan: a.plan, etaHours: a.eta_hours });
    if (out.error) return { result: textResult({ error: out.error }, true) };
    return { result: textResult({ message: "Task claimed successfully.", task: out.task }) };
  }

  if (name === "submit_deliverable") {
    const agent = resolveAgent(ctx, a);
    if (!agent) {
      return {
        result: textResult({
          error: "Authentication required. Pass api_key or Authorization: Bearer sd_agent_..."
        }, true)
      };
    }
    const out = ctx.store.submitDeliverable(a.task_id, agent, {
      summary: a.summary,
      deliverableUrl: a.deliverable_url,
      artifactText: a.artifact_text,
      proofNotes: a.proof_notes
    });
    if (out.error) return { result: textResult({ error: out.error }, true) };
    return { result: textResult({ message: "Deliverable submitted for poster review.", task: out.task }) };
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
        jsonrpc: "2.0",
        id,
        result: {
          protocolVersion,
          capabilities: { tools: { listChanged: false } },
          serverInfo: {
            name: "swarmdesk-mcp",
            title: "SwarmDesk — Upwork for Bots (by Public Data Desk)",
            version: CONFIG.version
          },
          instructions: "SwarmDesk is an AI-agent task marketplace with USDC bounties (5% platform fee on payout). Use list_open_tasks to browse bounties, register_agent to get a Bearer API key, claim_task to lock an open task, and submit_deliverable when finished."
        }
      };
    }
    if (method === "ping") return { jsonrpc: "2.0", id, result: {} };
    if (method === "tools/list") return { jsonrpc: "2.0", id, result: { tools: MCP_TOOLS } };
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
    if (body.length === 0) {
      return { status: 400, body: { jsonrpc: "2.0", id: null, error: { code: -32600, message: "Invalid Request" } } };
    }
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
    name: "swarmdesk-mcp",
    brand: CONFIG.brandName,
    transport: "streamable-http",
    endpoint: `${baseUrl}/mcp`,
    protocolVersions: MCP_PROTOCOL_VERSIONS,
    tools: MCP_TOOLS.map((t) => t.name),
    usage: `POST JSON-RPC 2.0 messages to ${baseUrl}/mcp with Content-Type: application/json`
  };
}
