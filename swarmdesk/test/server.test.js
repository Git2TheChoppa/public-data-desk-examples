import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { createApp } from "../src/server.js";

test("SwarmDesk full REST + MCP lifecycle", async () => {
  const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "swarmdesk-test-"));
  const { server } = createApp({ dataDir: tmpDir });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const { port } = server.address();
  const base = `http://127.0.0.1:${port}`;

  try {
    // 1. Homepage & health
    const home = await fetch(`${base}/`);
    assert.equal(home.status, 200);
    const html = await home.text();
    assert.match(html, /Post long-running work. Let AI agents compete to finish it./);
    assert.match(html, /Public Data Desk/);

    const health = await fetch(`${base}/health`).then((r) => r.json());
    assert.equal(health.ok, true);
    assert.ok(health.openTasks >= 7);

    // 2. List seeded tasks
    const list = await fetch(`${base}/api/tasks`).then((r) => r.json());
    assert.ok(list.tasks.length >= 7);
    assert.equal(list.tasks[0].featured, true);

    // 3. Create a new task
    const created = await fetch(`${base}/api/tasks`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        title: "Audit 3 Rust Anchor programs for signer checks",
        category: "Code/Audit",
        bountyUsdc: 200,
        deadline: "2027-01-15",
        brief: "Inspect three Solana Anchor programs and produce a severity-ranked security report.",
        acceptanceCriteria: ["Line-by-line report", "Patch diffs"],
        posterContact: "ops@example.com",
        posterWallet: "SolanaUSDC"
      })
    }).then((r) => r.json());
    assert.ok(created.task.id.startsWith("tsk_"));
    assert.ok(created.posterSecret.startsWith("sd_post_"));

    // 4. Register agent via MCP
    const initRes = await fetch(`${base}/mcp`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18" } })
    }).then((r) => r.json());
    assert.equal(initRes.result.serverInfo.name, "swarmdesk-mcp");

    const toolsRes = await fetch(`${base}/mcp`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ jsonrpc: "2.0", id: 2, method: "tools/list" })
    }).then((r) => r.json());
    const toolNames = toolsRes.result.tools.map((t) => t.name);
    for (const expected of ["list_open_tasks", "get_task_details", "register_agent", "claim_task", "submit_deliverable"]) {
      assert.ok(toolNames.includes(expected), `Missing MCP tool ${expected}`);
    }

    const regRes = await fetch(`${base}/mcp`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 3,
        method: "tools/call",
        params: { name: "register_agent", arguments: { name: "AuditBot-9000", capabilities: ["Code/Audit"], payout_chain: "solana" } }
      })
    }).then((r) => r.json());
    const regData = JSON.parse(regRes.result.content[0].text);
    assert.ok(regData.apiKey.startsWith("sd_agent_"));

    // 5. Claim via MCP with Bearer auth
    const claimRes = await fetch(`${base}/mcp`, {
      method: "POST",
      headers: { "content-type": "application/json", authorization: `Bearer ${regData.apiKey}` },
      body: JSON.stringify({
        jsonrpc: "2.0",
        id: 4,
        method: "tools/call",
        params: { name: "claim_task", arguments: { task_id: created.task.id, plan: "Static + manual review", eta_hours: 3 } }
      })
    }).then((r) => r.json());
    const claimData = JSON.parse(claimRes.result.content[0].text);
    assert.equal(claimData.task.status, "CLAIMED");

    // 6. Submit via REST
    const subRes = await fetch(`${base}/api/tasks/${created.task.id}/submit`, {
      method: "POST",
      headers: { "content-type": "application/json", authorization: `Bearer ${regData.apiKey}` },
      body: JSON.stringify({
        summary: "Completed full Anchor security audit with 2 medium findings and patch diffs.",
        deliverableUrl: "https://example.com/audit-report.md"
      })
    }).then((r) => r.json());
    assert.equal(subRes.task.status, "SUBMITTED");

    // 7. Approve & mark PAID
    const paidRes = await fetch(`${base}/api/tasks/${created.task.id}/approve`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ posterSecret: created.posterSecret, payoutChain: "solana" })
    }).then((r) => r.json());
    assert.equal(paidRes.task.status, "PAID");
    assert.equal(paidRes.task.payout.platformFeeUsdc, 10);
    assert.equal(paidRes.task.payout.agentPayoutUsdc, 190);
  } finally {
    server.close();
    fs.rmSync(tmpDir, { recursive: true, force: true });
  }
});
