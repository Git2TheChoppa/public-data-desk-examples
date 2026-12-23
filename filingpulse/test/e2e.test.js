import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";

const tmpDir = fs.mkdtempSync(path.join(os.tmpdir(), "filingpulse-test-"));
process.env.FILINGPULSE_DATA_DIR = tmpDir;

const { CONFIG } = await import("../src/config.js");
const { parseForm4Xml, scoreClusterBuy } = await import("../src/sec.js");
const { issueKeyDirect, extractUsdcDeltaFromTx } = await import("../src/keys.js");
const { createFilingPulseServer } = await import("../src/server.js");

const SAMPLE_XML = `<?xml version="1.0"?>
<ownershipDocument>
  <documentType>4</documentType>
  <periodOfReport>2026-12-21</periodOfReport>
  <issuer>
    <issuerCik>0001089872</issuerCik>
    <issuerName>GAIA, INC</issuerName>
    <issuerTradingSymbol>GAIA</issuerTradingSymbol>
  </issuer>
  <reportingOwner>
    <reportingOwnerId>
      <rptOwnerCik>0002162082</rptOwnerCik>
      <rptOwnerName>Carson, LLC</rptOwnerName>
    </reportingOwnerId>
    <reportingOwnerRelationship>
      <isDirector>false</isDirector>
      <isOfficer>false</isOfficer>
      <isTenPercentOwner>true</isTenPercentOwner>
    </reportingOwnerRelationship>
  </reportingOwner>
  <nonDerivativeTable>
    <nonDerivativeTransaction>
      <transactionDate><value>2026-12-21</value></transactionDate>
      <transactionCoding><transactionCode>P</transactionCode></transactionCoding>
      <transactionAmounts>
        <transactionShares><value>70000</value></transactionShares>
        <transactionPricePerShare><value>1.2312</value></transactionPricePerShare>
        <transactionAcquiredDisposedCode><value>A</value></transactionAcquiredDisposedCode>
      </transactionAmounts>
      <postTransactionAmounts>
        <sharesOwnedFollowingTransaction><value>2500000</value></sharesOwnedFollowingTransaction>
      </postTransactionAmounts>
      <ownershipNature>
        <directOrIndirectOwnership><value>D</value></directOrIndirectOwnership>
      </ownershipNature>
    </nonDerivativeTransaction>
  </nonDerivativeTable>
</ownershipDocument>`;

test("1. Form 4 XML parser accurately extracts open-market purchase & role", () => {
  const parsed = parseForm4Xml(SAMPLE_XML, { accessionNumber: "0002162082-26-000010", filingDate: "2026-12-23" });
  assert.equal(parsed.issuer.ticker, "GAIA");
  assert.equal(parsed.owner.name, "Carson, LLC");
  assert.equal(parsed.owner.role, "10% Owner");
  assert.equal(parsed.summary.openMarketBuyShares, 70000);
  assert.equal(parsed.summary.openMarketBuyUsd, 86184);
  assert.equal(parsed.summary.hasOpenMarketBuy, true);
});

test("2. Cluster-buy conviction scoring ranks multi-insider C-suite buys highest", () => {
  const singleDirector = scoreClusterBuy({
    totalBuyUsd: 10000,
    insiders: [{ role: "Director", isOfficer: false, isDirector: true, isTenPercentOwner: false }]
  });
  const clusterCeoCfo = scoreClusterBuy({
    totalBuyUsd: 750000,
    insiders: [
      { role: "Chief Executive Officer", isOfficer: true, isDirector: true, isTenPercentOwner: false },
      { role: "Chief Financial Officer", isOfficer: true, isDirector: false, isTenPercentOwner: false }
    ]
  });
  assert.ok(clusterCeoCfo > singleDirector, `Expected ${clusterCeoCfo} > ${singleDirector}`);
  assert.ok(clusterCeoCfo >= 80, `Expected high conviction >= 80, got ${clusterCeoCfo}`);
});

test("3. Solana USDC balance delta verifier validates recipient & mint strictly", () => {
  const validTx = {
    meta: {
      err: null,
      preTokenBalances: [{ mint: CONFIG.solanaUsdcMint, owner: CONFIG.payToSolana, uiTokenAmount: { amount: "1000000" } }],
      postTokenBalances: [{ mint: CONFIG.solanaUsdcMint, owner: CONFIG.payToSolana, uiTokenAmount: { amount: "80000000" } }]
    }
  };
  const res = extractUsdcDeltaFromTx(validTx);
  assert.equal(res.ok, true);
  assert.equal(res.deltaAtomic, 79_000_000);

  const failedTx = { meta: { err: { InstructionError: [0, "Custom"] }, preTokenBalances: [], postTokenBalances: [] } };
  assert.equal(extractUsdcDeltaFromTx(failedTx).ok, false);
});

test("4. Full HTTP server: landing, pricing, x402 402 challenge, live SEC EDGAR & API key metering + claim replay protection", async () => {
  const mockSig = "5VERv8NMvzbJMEkV8xnrLkEaWRtSz9CosKDYjCJjBRnbJLgp8uirBgmQpjKhoR4tjF3ZpRzrFmBV6UjKdiSZkQUW";
  const mockRpcFetch = async () => ({
    json: async () => ({
      jsonrpc: "2.0",
      id: 1,
      result: {
        meta: {
          err: null,
          preTokenBalances: [{ mint: CONFIG.solanaUsdcMint, owner: CONFIG.payToSolana, uiTokenAmount: { amount: "0" } }],
          postTokenBalances: [{ mint: CONFIG.solanaUsdcMint, owner: CONFIG.payToSolana, uiTokenAmount: { amount: "29000000" } }]
        }
      }
    })
  });

  const server = createFilingPulseServer({ rpcFetch: mockRpcFetch });
  await new Promise((resolve) => server.listen(0, "127.0.0.1", resolve));
  const port = server.address().port;
  const base = `http://127.0.0.1:${port}`;

  try {
    // 4a. Landing page & health & x402 manifest
    const [homeRes, healthRes, manifestRes] = await Promise.all([
      fetch(`${base}/`),
      fetch(`${base}/health`),
      fetch(`${base}/.well-known/x402`)
    ]);
    assert.equal(homeRes.status, 200);
    const homeHtml = await homeRes.text();
    assert.ok(homeHtml.includes("FilingPulse"));
    assert.ok(homeHtml.includes("Public Data Desk"));
    assert.equal(healthRes.status, 200);
    const manifest = await manifestRes.json();
    assert.equal(manifest.x402Version, 2);
    assert.equal(manifest.resources.length, 5);

    // 4b. Unpaid request to paid endpoint MUST return HTTP 402 with valid x402 Solana USDC terms
    const unpaidRes = await fetch(`${base}/v1/insider/recent`);
    assert.equal(unpaidRes.status, 402);
    const paymentReqHeader = unpaidRes.headers.get("payment-required");
    assert.ok(paymentReqHeader, "Missing PAYMENT-REQUIRED header");
    const unpaidBody = await unpaidRes.json();
    assert.equal(unpaidBody.x402Version, 2);
    assert.equal(unpaidBody.accepts[0].network, CONFIG.baseNetworkV2);
    assert.equal(unpaidBody.accepts[0].payTo, CONFIG.payToBase);
    assert.equal(unpaidBody.accepts[0].asset, CONFIG.baseUsdcContract);
    assert.equal(unpaidBody.accepts[0].amount, "10000");
    assert.equal(unpaidBody.accepts[1].network, CONFIG.solanaNetworkV2);
    assert.equal(unpaidBody.accepts[1].payTo, CONFIG.payToSolana);
    assert.equal(unpaidBody.accepts[1].asset, CONFIG.solanaUsdcMint);
    assert.equal(unpaidBody.accepts[1].amount, "10000");

    // 4c. Self-serve Solana USDC API key claim + replay protection
    const claim1 = await fetch(`${base}/v1/keys/claim`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ txSig: mockSig, tier: "starter", email: "buyer@example.com" })
    });
    assert.equal(claim1.status, 201);
    const claim1Json = await claim1.json();
    assert.ok(claim1Json.apiKey.startsWith("fp_live_"));

    const claimReplay = await fetch(`${base}/v1/keys/claim`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ txSig: mockSig, tier: "starter" })
    });
    assert.equal(claimReplay.status, 409);

    // 4d. Paid live SEC EDGAR calls with minted key
    const recentRes = await fetch(`${base}/v1/insider/recent?days=7&limit=3`, {
      headers: { "X-API-Key": claim1Json.apiKey }
    });
    assert.equal(recentRes.status, 200);
    assert.equal(recentRes.headers.get("x-quota-remaining"), "4999");
    const recentJson = await recentRes.json();
    assert.ok(recentJson.returned >= 1, "Expected live SEC Form 4 filings");

    const eventsRes = await fetch(`${base}/v1/filings/events/AAPL?limit=5`, {
      headers: { "X-API-Key": claim1Json.apiKey }
    });
    assert.equal(eventsRes.status, 200);
    const eventsJson = await eventsRes.json();
    assert.equal(eventsJson.company.ticker, "AAPL");
    assert.ok(eventsJson.eventCount >= 1, "Expected live AAPL 8-K/13D/S-3 events");

    // 4e. Quota exhaustion returns 429
    const tinyKey = issueKeyDirect({ tierKey: "starter", customQuota: 1 });
    const ok1 = await fetch(`${base}/v1/filings/events/AAPL?limit=2`, { headers: { "X-API-Key": tinyKey.apiKey } });
    assert.equal(ok1.status, 200);
    const exhausted = await fetch(`${base}/v1/filings/events/AAPL?limit=2`, { headers: { "X-API-Key": tinyKey.apiKey } });
    assert.equal(exhausted.status, 429);
  } finally {
    server.close();
  }
});

test("5. MCP stdio server responds cleanly to initialize & tools/list", async () => {
  const proc = spawn(process.execPath, [new URL("../src/mcp.js", import.meta.url).pathname], {
    stdio: ["pipe", "pipe", "pipe"]
  });

  const responses = [];
  proc.stdout.setEncoding("utf8");
  let buf = "";
  const done = new Promise((resolve, reject) => {
    const timeout = setTimeout(() => reject(new Error("MCP timeout")), 5000);
    proc.stdout.on("data", (chunk) => {
      buf += chunk;
      const lines = buf.split("\n");
      buf = lines.pop() || "";
      for (const l of lines) {
        if (!l.trim()) continue;
        responses.push(JSON.parse(l));
        if (responses.length >= 2) {
          clearTimeout(timeout);
          resolve();
        }
      }
    });
  });

  proc.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 1, method: "initialize", params: {} }) + "\n");
  proc.stdin.write(JSON.stringify({ jsonrpc: "2.0", id: 2, method: "tools/list", params: {} }) + "\n");
  await done;
  proc.kill();

  assert.equal(responses[0].result.serverInfo.name, "filingpulse-mcp");
  assert.equal(responses[1].result.tools.length, 5);
});
