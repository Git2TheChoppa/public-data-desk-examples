import test from "node:test";
import assert from "node:assert/strict";
import http from "node:http";
import { createPolyEdgeServer } from "../src/server.js";
import { issueKeyDirect } from "../src/keys.js";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";

process.env.POLYEDGE_DATA_DIR = fs.mkdtempSync(path.join(os.tmpdir(), "polyedge-test-"));

// undici fetch forbids overriding Host, so use node:http for the public-host check
function rawGet(port, p, headers) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: "127.0.0.1", port, path: p, headers }, (res) => {
      let b = "";
      res.on("data", (c) => (b += c));
      res.on("end", () => resolve({ status: res.statusCode, body: b }));
    });
    req.on("error", reject);
    req.end();
  });
}

test("PolyEdge live end-to-end", async () => {
  const server = createPolyEdgeServer();
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  const port = server.address().port;
  const base = `http://127.0.0.1:${port}`;
  try {
    let r = await fetch(base + "/health");
    assert.equal(r.status, 200);
    r = await fetch(base + "/");
    assert.equal(r.status, 200);
    assert.match(await r.text(), /PolyEdge Pro/);
    r = await fetch(base + "/v1/sample");
    const s = await r.json();
    assert.ok(s.stats.eventsScanned > 0);
    assert.ok(s.freeOpportunities.length <= 3);
    const raw = await rawGet(port, "/v1/arbs", { Host: "polyedge.onrender.com", "X-Forwarded-Proto": "https" });
    assert.equal(raw.status, 402);
    const p = JSON.parse(raw.body);
    assert.equal(p.x402Version, 2);
    assert.equal(p.accepts[0].network, "eip155:8453");
    assert.equal(p.accepts[0].payTo, "0xe079A87621f74467A4b3B8411cEe3a1C536245da");
    assert.equal(p.accepts[1].network, "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp");
    assert.equal(p.accepts[1].payTo, "CDYwXPcDMGr3pBn7ssEJHE1xVrRyGdphVfkvMjWePuxj");
    assert.ok(p.accepts[0].resource.startsWith("https://polyedge.onrender.com/"));
    assert.ok(p.extensions?.bazaar?.info?.input?.type === "http");
    assert.equal(p.resource?.serviceName, "PolyEdge");
    const wk = await fetch(base + "/.well-known/x402").then((x) => x.json());
    assert.equal(wk.x402Version, 2);
    assert.ok(wk.resources.length >= 3);
    const rpc = (body, headers = {}) => fetch(base + "/mcp", { method: "POST", headers: { "Content-Type": "application/json", Accept: "application/json, text/event-stream", ...headers }, body: JSON.stringify(body) }).then((x) => x.json());
    const init = await rpc({ jsonrpc: "2.0", id: 1, method: "initialize", params: { protocolVersion: "2025-06-18" } });
    assert.equal(init.result.serverInfo.name, "polyedge-mcp");
    const list = await rpc({ jsonrpc: "2.0", id: 2, method: "tools/list" });
    assert.deepEqual(list.result.tools.map((t) => t.name), ["get_free_polymarket_snapshot", "get_live_arbs", "get_volume_movers", "get_market_edge"]);
    const free = await rpc({ jsonrpc: "2.0", id: 3, method: "tools/call", params: { name: "get_free_polymarket_snapshot", arguments: {} } });
    assert.equal(free.result.isError, false);
    const paid = await rpc({ jsonrpc: "2.0", id: 4, method: "tools/call", params: { name: "get_live_arbs", arguments: {} } });
    assert.equal(paid.result.isError, true);
    const key = issueKeyDirect({ tierKey: "monthly" }).apiKey;
    r = await fetch(base + "/v1/arbs?limit=5", { headers: { "X-API-Key": key } });
    assert.equal(r.status, 200);
    const paidOk = await rpc({ jsonrpc: "2.0", id: 5, method: "tools/call", params: { name: "get_volume_movers", arguments: { limit: 3 } } }, { "X-API-Key": key });
    assert.equal(paidOk.result.isError, false);
    r = await fetch(base + "/v1/keys/claim", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ txSig: "bad", tier: "monthly" }) });
    assert.equal(r.status, 400);
  } finally {
    server.close();
  }
});
