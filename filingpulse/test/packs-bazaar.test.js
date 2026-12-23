import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { execFileSync } from "node:child_process";

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "filingpulse-packs-test-"));
process.env.FILINGPULSE_DATA_DIR = tmpDir;

const { CONFIG } = await import("../src/config.js");
const { createFilingPulseServer } = await import("../src/server.js");
const { buildBazaarExtension, BAZAAR_ENDPOINT_KEYS } = await import("../src/bazaar.js");

const B58 = "123456789ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz";
const fakeSig = (seed) => Array.from({ length: 88 }, (_, i) => B58[(i * 7 + seed * 13 + 3) % 58]).join("");

function rpcReturning(amountAtomic, { err = null, missing = false } = {}) {
  return async () => ({
    json: async () => ({
      jsonrpc: "2.0",
      id: 1,
      result: missing
        ? null
        : {
            meta: {
              err,
              preTokenBalances: [{ mint: CONFIG.solanaUsdcMint, owner: CONFIG.payToSolana, uiTokenAmount: { amount: "0" } }],
              postTokenBalances: [{ mint: CONFIG.solanaUsdcMint, owner: CONFIG.payToSolana, uiTokenAmount: { amount: String(amountAtomic) } }]
            }
          }
    })
  });
}

async function withServer(rpcFetch, fn) {
  const server = createFilingPulseServer({ rpcFetch });
  await new Promise((r) => server.listen(0, "127.0.0.1", r));
  try {
    await fn(`http://127.0.0.1:${server.address().port}`);
  } finally {
    server.close();
  }
}

const post = (url, body) =>
  fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

test("6. x402 v2 402 responses carry PayAI Bazaar extensions.bazaar for all 5 endpoints", async () => {
  await withServer(fetch, async (base) => {
    const paths = [
      ["/v1/insider/recent", null],
      ["/v1/signals/cluster-buys", null],
      ["/v1/insider/ticker/AAPL", "/v1/insider/ticker/:ticker"],
      ["/v1/filings/events/MSFT", "/v1/filings/events/:ticker"],
      ["/v1/bundle/company-intel/TSLA", "/v1/bundle/company-intel/:ticker"]
    ];
    assert.equal(BAZAAR_ENDPOINT_KEYS.length, 5);
    for (const [p, tmpl] of paths) {
      const res = await fetch(`${base}${p}`);
      assert.equal(res.status, 402, p);
      const body = await res.json();
      const hdr = JSON.parse(Buffer.from(res.headers.get("payment-required"), "base64").toString("utf8"));
      assert.deepEqual(hdr.extensions, body.extensions, "PAYMENT-REQUIRED header mirrors body extensions");
      const bz = body.extensions?.bazaar;
      assert.ok(bz, `${p} missing extensions.bazaar`);
      assert.equal(bz.info.input.type, "http");
      assert.equal(bz.info.input.method, "GET");
      assert.equal(bz.info.output.type, "json");
      assert.equal(typeof bz.info.output.example, "object");
      assert.equal(bz.schema.type, "object");
      assert.equal(body.resource.serviceName, "FilingPulse");
      assert.ok(body.resource.url.startsWith(base));
      assert.equal(body.accepts[0].network, CONFIG.baseNetworkV2);
      assert.equal(body.accepts[0].payTo, CONFIG.payToBase);
      assert.equal(body.accepts[1].payTo, CONFIG.payToSolana);
      if (tmpl) {
        assert.equal(bz.routeTemplate, tmpl);
        assert.ok(bz.info.input.pathParams.ticker);
        const ex = bz.schema.properties.input.properties.pathParams.properties.ticker.examples?.[0];
        assert.ok(ex, "dynamic route must declare a path param example");
      } else {
        assert.equal(bz.routeTemplate, undefined);
      }
    }
  });
});

test("7. extensions.bazaar validates with the official @x402/extensions validator (when installed)", async (t) => {
  let mod;
  for (const spec of ["@x402/extensions/bazaar", "/tmp/x402val/node_modules/@x402/extensions/dist/esm/bazaar/index.mjs"]) {
    try {
      mod = await import(spec);
      break;
    } catch {}
  }
  if (!mod) return t.skip("@x402/extensions not installed");
  for (const key of BAZAAR_ENDPOINT_KEYS) {
    const ext = buildBazaarExtension(key);
    const v = mod.validateDiscoveryExtension(ext);
    assert.equal(v.valid, true, `${key}: ${JSON.stringify(v.errors)}`);
    const s = mod.validateDiscoveryExtensionSpec(ext);
    assert.equal(s.valid, true, `${key} spec: ${JSON.stringify(s.errors)}`);
  }
});

test("8. $39 n8n Pro Pack: landing, claim, zip/json download, underpayment, replay + cross-product replay protection", async () => {
  // 8a. Landing / details
  await withServer(rpcReturning(39_000_000), async (base) => {
    const html = await fetch(`${base}/packs/n8n-pro`);
    assert.equal(html.status, 200);
    const page = await html.text();
    assert.ok(page.includes("n8n Pro Pack"));
    assert.ok(page.includes(CONFIG.payToSolana));
    assert.ok(page.includes("$39"));
    const json = await (await fetch(`${base}/packs/n8n-pro?format=json`)).json();
    assert.equal(json.priceUsd, 39);
    assert.equal(json.payment.payTo, "CDYwXPcDMGr3pBn7ssEJHE1xVrRyGdphVfkvMjWePuxj");
    assert.equal(json.packAvailable, true);
    assert.equal(json.contents.filter((c) => c.startsWith("workflows/")).length, 5);
  });

  const packSig = fakeSig(1);
  let token;
  await withServer(rpcReturning(39_000_000), async (base) => {
    // bad format
    assert.equal((await post(`${base}/v1/packs/n8n-pro/claim`, { txSig: "nope" })).status, 400);
    // success
    const c = await post(`${base}/v1/packs/n8n-pro/claim`, { txSig: packSig });
    assert.equal(c.status, 201);
    const cj = await c.json();
    token = cj.downloadToken;
    assert.ok(token && token.includes("."));
    assert.ok(cj.downloadUrl.includes("/v1/packs/n8n-pro/download?token="));

    // zip download
    const z = await fetch(cj.downloadUrl);
    assert.equal(z.status, 200);
    assert.equal(z.headers.get("content-type"), "application/zip");
    const zipBuf = Buffer.from(await z.arrayBuffer());
    assert.equal(zipBuf.readUInt32LE(0), 0x04034b50);
    const zipPath = path.join(tmpDir, "pack.zip");
    fs.writeFileSync(zipPath, zipBuf);
    const listing = execFileSync("python3", ["-c", `import zipfile,sys;z=zipfile.ZipFile(sys.argv[1]);assert z.testzip() is None;print("\\n".join(z.namelist()))`, zipPath]).toString();
    const names = listing.trim().split("\n");
    assert.equal(names.filter((n) => /workflows\/0\d-.*\.json$/.test(n)).length, 5);
    assert.ok(names.some((n) => n.endsWith("SETUP.md")));
    assert.ok(!names.some((n) => n.endsWith("LISTING-COPY.md")), "internal listing copy must not ship");

    // json bundle
    const j = await fetch(cj.downloadJsonUrl);
    assert.equal(j.status, 200);
    const bundle = await j.json();
    assert.ok(bundle.fileCount >= 10);

    // tampered / missing token
    assert.equal((await fetch(`${base}/v1/packs/n8n-pro/download?token=${token}x`)).status, 403);
    assert.equal((await fetch(`${base}/v1/packs/n8n-pro/download`)).status, 403);

    // replay of pack claim -> 409
    assert.equal((await post(`${base}/v1/packs/n8n-pro/claim`, { txSig: packSig })).status, 409);
    // pack payment cannot also mint an API key
    assert.equal((await post(`${base}/v1/keys/claim`, { txSig: packSig, tier: "starter" })).status, 409);

    // direct zip via claim?download=zip on a fresh payment
  });

  // underpayment ($29 starter payment) rejected
  await withServer(rpcReturning(29_000_000), async (base) => {
    const r = await post(`${base}/v1/packs/n8n-pro/claim`, { txSig: fakeSig(2) });
    assert.equal(r.status, 402);
  });
  // failed tx rejected
  await withServer(rpcReturning(39_000_000, { err: { InstructionError: [0, "Custom"] } }), async (base) => {
    assert.equal((await post(`${base}/v1/packs/n8n-pro/claim`, { txSig: fakeSig(3) })).status, 402);
  });
  // unknown tx
  await withServer(rpcReturning(0, { missing: true }), async (base) => {
    assert.equal((await post(`${base}/v1/packs/n8n-pro/claim`, { txSig: fakeSig(4) })).status, 404);
  });
  // wrong recipient (USDC went elsewhere)
  await withServer(async () => ({ json: async () => ({ result: { meta: { err: null, preTokenBalances: [], postTokenBalances: [{ mint: CONFIG.solanaUsdcMint, owner: "11111111111111111111111111111111", uiTokenAmount: { amount: "39000000" } }] } } }) }), async (base) => {
    assert.equal((await post(`${base}/v1/packs/n8n-pro/claim`, { txSig: fakeSig(5) })).status, 402);
  });

  // overpayment ($50) accepted, and direct zip returned when requested
  await withServer(rpcReturning(50_000_000), async (base) => {
    const r = await fetch(`${base}/v1/packs/n8n-pro/claim?download=zip`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ txSig: fakeSig(6) })
    });
    assert.equal(r.status, 200);
    assert.equal(r.headers.get("content-type"), "application/zip");
    assert.ok(r.headers.get("x-download-token"));
  });

  // API-key payment cannot later be reused to claim the pack
  const keySig = fakeSig(7);
  await withServer(rpcReturning(79_000_000), async (base) => {
    assert.equal((await post(`${base}/v1/keys/claim`, { txSig: keySig, tier: "pro" })).status, 201);
    assert.equal((await post(`${base}/v1/packs/n8n-pro/claim`, { txSig: keySig })).status, 409);
  });

  // concurrent double-claim of one signature yields exactly one success
  await withServer(rpcReturning(39_000_000), async (base) => {
    const sig = fakeSig(8);
    const rs = await Promise.all([1, 2, 3].map(() => post(`${base}/v1/packs/n8n-pro/claim`, { txSig: sig })));
    const codes = rs.map((r) => r.status).sort();
    assert.deepEqual(codes, [201, 409, 409]);
  });
});
