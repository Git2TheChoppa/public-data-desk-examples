import { CONFIG } from "./config.js";

export function renderLandingHtml(baseUrl = CONFIG.publicBaseUrl) {
  const wallet = CONFIG.payToSolana;
  return `<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>FilingPulse — Real-Time SEC Form 4 Insider Trading &amp; Catalyst API</title>
  <meta name="description" content="Real-time SEC EDGAR Form 4 insider buys, cluster-buy conviction scores, 8-K material events, and 13D/13G activist alerts. Pay per call in USDC via x402 on Solana or claim a monthly API key." />
  <style>
    :root { --bg:#071019; --card:#0e1b29; --line:#1e3348; --text:#e8f1f8; --muted:#8fa9bf; --accent:#18d2b4; --accent2:#38bdf8; }
    * { box-sizing:border-box; }
    body { margin:0; font-family: ui-sans-serif, system-ui, -apple-system, Segoe UI, Roboto, sans-serif; background:var(--bg); color:var(--text); line-height:1.55; }
    .wrap { max-width:1040px; margin:0 auto; padding:36px 20px 72px; }
    header { display:flex; justify-content:space-between; align-items:center; border-bottom:1px solid var(--line); padding-bottom:18px; margin-bottom:40px; }
    .brand { font-weight:800; font-size:20px; letter-spacing:-0.02em; }
    .brand span { color:var(--accent); }
    .pill { display:inline-block; font-size:12px; font-weight:600; color:var(--accent); border:1px solid rgba(24,210,180,.35); background:rgba(24,210,180,.08); padding:4px 10px; border-radius:999px; }
    h1 { font-size:40px; line-height:1.12; margin:14px 0 16px; letter-spacing:-0.03em; max-width:780px; }
    .sub { color:var(--muted); font-size:18px; max-width:720px; margin-bottom:28px; }
    .cta-row { display:flex; flex-wrap:wrap; gap:12px; margin-bottom:40px; }
    .btn { display:inline-block; text-decoration:none; font-weight:700; padding:11px 18px; border-radius:8px; font-size:14px; cursor:pointer; border:none; }
    .btn-primary { background:var(--accent); color:#04151c; }
    .btn-ghost { background:var(--card); color:var(--text); border:1px solid var(--line); }
    .grid { display:grid; grid-template-columns:repeat(auto-fit,minmax(280px,1fr)); gap:16px; margin:24px 0 40px; }
    .card { background:var(--card); border:1px solid var(--line); border-radius:12px; padding:20px; }
    .card h3 { margin:0 0 8px; font-size:17px; }
    .price { font-size:28px; font-weight:800; color:var(--accent); margin:6px 0 10px; }
    .muted { color:var(--muted); font-size:14px; }
    table { width:100%; border-collapse:collapse; margin:16px 0 32px; font-size:14px; }
    th, td { text-align:left; padding:11px 12px; border-bottom:1px solid var(--line); }
    th { color:var(--muted); font-weight:600; }
    code, pre { font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace; font-size:13px; }
    pre { background:#050b12; border:1px solid var(--line); border-radius:10px; padding:14px; overflow:auto; color:#cfe8ff; }
    .endpoint { color:var(--accent2); font-weight:600; }
    footer { margin-top:48px; padding-top:20px; border-top:1px solid var(--line); color:var(--muted); font-size:13px; display:flex; justify-content:space-between; flex-wrap:wrap; gap:10px; }
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <div class="brand">Filing<span>Pulse</span> <span class="muted" style="font-weight:500;font-size:13px;">by Public Data Desk</span></div>
      <div class="pill">x402 Solana USDC + Monthly API Keys</div>
    </header>

    <div class="pill">Live SEC EDGAR XML &amp; Submissions Intelligence</div>
    <h1>Real-Time SEC Form 4 Insider Buys &amp; Catalyst API for AI Agents &amp; Quants</h1>
    <p class="sub">
      Clean JSON parsed straight from live SEC EDGAR Form 4 XML, 8-K material events, and SC 13D/13G activist filings — with multi-insider cluster-buy Conviction Scores (0–100).
      Pay per call in USDC on Solana via <strong>x402</strong> (zero signup, gas sponsored by PayAI) or claim a monthly API key on-chain in 10 seconds.
    </p>

    <div class="cta-row">
      <button class="btn btn-primary" onclick="loadSample()">Run Live Sample Query</button>
      <a class="btn btn-ghost" href="${baseUrl}/v1/pricing">JSON Pricing &amp; Schema</a>
      <a class="btn btn-ghost" href="${baseUrl}/.well-known/x402">x402 Discovery Manifest</a>
      <a class="btn btn-ghost" href="${baseUrl}/packs/n8n-pro">n8n Pro Pack — $39 USDC</a>
    </div>

    <div id="sampleBox" style="display:none;margin-bottom:36px;">
      <div class="muted" style="margin-bottom:6px;">Live response from <code>GET /v1/sample</code>:</div>
      <pre id="sampleOut">Loading live SEC EDGAR Form 4 filings...</pre>
    </div>

    <h2>Pay-Per-Call Endpoints (x402 Solana USDC)</h2>
    <table>
      <thead>
        <tr><th>Endpoint</th><th>Price / Call</th><th>What You Get</th></tr>
      </thead>
      <tbody>
        <tr><td class="endpoint">GET /v1/insider/recent</td><td>$0.01 USDC</td><td>Live Form 4 insider buys &amp; sells parsed from SEC XML (<code>?days=7&amp;limit=15&amp;buysOnly=true</code>)</td></tr>
        <tr><td class="endpoint">GET /v1/insider/ticker/:ticker</td><td>$0.02 USDC</td><td>Ticker-specific insider flow, net open-market USD, buyer/seller count &amp; sentiment</td></tr>
        <tr><td class="endpoint">GET /v1/signals/cluster-buys</td><td>$0.05 USDC</td><td>Ranked multi-insider open-market cluster buys with Conviction Score (0–100)</td></tr>
        <tr><td class="endpoint">GET /v1/filings/events/:ticker</td><td>$0.02 USDC</td><td>Decoded 8-K material events, SC 13D/13G activist stakes &amp; S-3/424B dilution alerts</td></tr>
        <tr><td class="endpoint">GET /v1/bundle/company-intel/:ticker</td><td>$0.05 USDC</td><td>Complete AI-agent dossier: profile + insider flow + catalysts in one call</td></tr>
      </tbody>
    </table>

    <h2>Monthly API Key Tiers (Self-Serve Solana USDC)</h2>
    <div class="grid">
      <div class="card">
        <h3>Starter</h3>
        <div class="price">$29 <span class="muted">/ 30 days</span></div>
        <p class="muted">5,000 API calls/mo across all endpoints. Ideal for indie algo traders &amp; personal Claude/Cursor MCP setups.</p>
      </div>
      <div class="card">
        <h3>Pro</h3>
        <div class="price">$79 <span class="muted">/ 30 days</span></div>
        <p class="muted">25,000 API calls/mo. Ideal for systematic signal scanners, finance newsletters &amp; active trading bots.</p>
      </div>
      <div class="card">
        <h3>Quant / Agency</h3>
        <div class="price">$199 <span class="muted">/ 30 days</span></div>
        <p class="muted">100,000 API calls/mo. Full access for multi-agent research desks, funds &amp; fintech backends.</p>
      </div>
    </div>

    <h2>Instant Self-Serve API Key Activation</h2>
    <p class="muted">
      1. Send <strong>29</strong>, <strong>79</strong>, or <strong>199 USDC</strong> (Solana SPL mint <code>EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v</code>) to:<br />
      <code>${wallet}</code><br />
      2. Submit your Solana transaction signature to receive your live <code>fp_live_...</code> API key immediately:
    </p>
    <pre>curl -X POST ${baseUrl}/v1/keys/claim \
  -H "Content-Type: application/json" \
  -d '{"txSig":"&lt;YOUR_SOLANA_TX_SIGNATURE&gt;","tier":"pro","email":"you@domain.com"}'</pre>

    <h2>Use in Claude Desktop / Cursor / AI Agents (MCP)</h2>
    <p class="muted">FilingPulse exposes a live <strong>Streamable HTTP MCP</strong> server. Point any MCP client that supports remote servers at:</p>
    <pre>${baseUrl}/mcp</pre>
    <p class="muted">Claude Desktop / Cursor remote config (<code>mcp-remote</code> bridges stdio-only clients):</p>
    <pre>{
  "mcpServers": {
    "filingpulse": {
      "url": "${baseUrl}/mcp",
      "headers": {
        "X-API-Key": "fp_live_your_key_here"
      }
    }
  }
}</pre>
    <pre>{
  "mcpServers": {
    "filingpulse": {
      "command": "npx",
      "args": ["-y", "mcp-remote", "${baseUrl}/mcp"]
    }
  }
}</pre>
    <pre>curl -X POST ${baseUrl}/mcp -H "Content-Type: application/json" \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'</pre>
    <p class="muted">Tools: <code>get_free_sample</code> (free), <code>get_recent_insider_trades</code>, <code>get_ticker_insider_flow</code>, <code>get_cluster_buys</code>, <code>get_material_events</code> (8-K / 13D / 13G), <code>get_company_intel_bundle</code>. Paid tools use the same x402 USDC or X-API-Key rails as the HTTP API.</p>

    <p class="muted">Listed on Glama: <a href="https://glama.ai/mcp/connectors/com.onrender.filingpulse-api-0s4g/filing-pulse-live-mcp-public-data-desk" rel="noopener">FilingPulse Live MCP (Public Data Desk)</a>. Browse the tools, see the quality score, and test the server online with the MCP Inspector.</p>

    <footer>
      <div>FilingPulse — Built by Public Data Desk</div>
      <div>Support: ekhobot@mail.grokbot.com · Data source: Official SEC EDGAR (100% public filings, informational only, not investment advice)</div>
    </footer>
  </div>
  <script>
    async function loadSample() {
      const box = document.getElementById("sampleBox");
      const out = document.getElementById("sampleOut");
      box.style.display = "block";
      out.textContent = "Fetching live SEC EDGAR Form 4 filings...";
      try {
        const res = await fetch("/v1/sample");
        const data = await res.json();
        out.textContent = JSON.stringify(data, null, 2);
      } catch (e) {
        out.textContent = "Error: " + e.message;
      }
    }
  </script>
</body>
</html>`;
}
