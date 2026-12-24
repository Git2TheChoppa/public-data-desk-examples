import { CONFIG } from "./config.js";

export function renderDashboard(baseUrl) {
  const wallet = CONFIG.payToSolana;
  return `<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>PolyEdge — Live Polymarket Arbitrage, Mispricing & Mover Scanner</title>
<meta name="allmcps-verification" content="allmcps-site-verification=polyedge:5ca40732-ab29-4a74-8e27-cb8cb225aa2b" />
<meta name="description" content="Live Polymarket scanner: multi-outcome arbitrage and mispricing baskets priced from real order books, 24h biggest movers, volume spikes and wide-spread markets. Free dashboard, Pro API and MCP for traders and AI agents.">
<style>
:root{--bg:#070b12;--panel:#0e1522;--panel2:#121b2b;--line:#1e2a3d;--txt:#e6edf7;--mut:#8a9bb5;--grn:#22c58b;--red:#ff5c7a;--amb:#f5b942;--blu:#4f8cff;--pur:#a678ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--txt);font:14px/1.45 ui-sans-serif,system-ui,-apple-system,Segoe UI,Roboto,Inter,sans-serif}
a{color:var(--blu);text-decoration:none}a:hover{text-decoration:underline}
header{position:sticky;top:0;z-index:5;background:rgba(7,11,18,.92);backdrop-filter:blur(8px);border-bottom:1px solid var(--line)}
.wrap{max-width:1240px;margin:0 auto;padding:0 18px}
.nav{display:flex;align-items:center;justify-content:space-between;height:58px;gap:12px}
.logo{font-weight:800;font-size:20px;letter-spacing:.2px}.logo span{color:var(--grn)}
.nav nav{display:flex;gap:16px;align-items:center}.nav nav a{color:var(--mut)}
.btn{display:inline-block;background:var(--grn);color:#04130d;font-weight:700;padding:8px 14px;border-radius:8px;border:0;cursor:pointer}
.btn.alt{background:transparent;color:var(--txt);border:1px solid var(--line)}
.hero{padding:28px 0 10px}.hero h1{margin:0 0 6px;font-size:28px}.hero p{margin:0;color:var(--mut);max-width:820px}
.live{display:inline-flex;align-items:center;gap:6px;color:var(--grn);font-weight:600;font-size:12px}
.dot{width:8px;height:8px;border-radius:50%;background:var(--grn);box-shadow:0 0 0 0 rgba(34,197,139,.7);animation:p 1.6s infinite}
@keyframes p{70%{box-shadow:0 0 0 8px rgba(34,197,139,0)}100%{box-shadow:0 0 0 0 rgba(34,197,139,0)}}
.stats{display:grid;grid-template-columns:repeat(6,1fr);gap:10px;margin:18px 0}
.stat{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px}
.stat b{display:block;font-size:20px}.stat small{color:var(--mut)}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.card{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:14px;margin-bottom:14px}
.card h2{margin:0 0 10px;font-size:16px;display:flex;justify-content:space-between;align-items:center;gap:8px}
.card h2 small{color:var(--mut);font-weight:400}
table{width:100%;border-collapse:collapse}th,td{padding:7px 6px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}
th{color:var(--mut);font-weight:600;font-size:12px;text-transform:uppercase;letter-spacing:.04em}
td.n,th.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.up{color:var(--grn)}.dn{color:var(--red)}
.tag{display:inline-block;font-size:11px;padding:2px 7px;border-radius:999px;border:1px solid var(--line);color:var(--mut);white-space:nowrap}
.tag.arb{color:#04130d;background:var(--grn);border-color:var(--grn);font-weight:700}
.tag.fee{color:var(--amb);border-color:var(--amb)}.tag.dev{color:var(--blu);border-color:var(--blu)}
.tag.inc{color:var(--pur);border-color:var(--pur)}.tag.ws{color:var(--amb);border-color:var(--amb)}
.opp{border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:10px;background:var(--panel2)}
.opp .t{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap}.opp .t b{font-size:15px}
.kv{display:flex;gap:16px;flex-wrap:wrap;margin-top:8px;color:var(--mut)}.kv b{color:var(--txt)}
.legs{margin-top:8px;font-size:12px;color:var(--mut)}.legs summary{cursor:pointer}
.locked{position:relative;margin-top:6px}
.blur{filter:blur(6px);user-select:none;pointer-events:none;opacity:.75}
.gate{position:absolute;inset:0;display:flex;align-items:center;justify-content:center}
.gate .box{background:rgba(7,11,18,.9);border:1px solid var(--grn);border-radius:12px;padding:16px 20px;text-align:center;max-width:420px}
.pro{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.plan{border:1px solid var(--line);border-radius:10px;padding:14px;background:var(--panel2);cursor:pointer}
.plan.sel{border-color:var(--grn);box-shadow:0 0 0 1px var(--grn) inset}.plan .price{font-size:26px;font-weight:800}
code,.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12.5px}
.wallet{background:#060a10;border:1px dashed var(--line);border-radius:8px;padding:8px 10px;word-break:break-all}
input{width:100%;background:#060a10;border:1px solid var(--line);color:var(--txt);border-radius:8px;padding:9px 10px;margin:6px 0}
.muted{color:var(--mut)}ol li{margin:6px 0}
pre{background:#060a10;border:1px solid var(--line);border-radius:8px;padding:10px;overflow:auto;font-size:12px}
footer{color:var(--mut);padding:24px 0 40px;font-size:12px}
@media(max-width:900px){.stats{grid-template-columns:repeat(3,1fr)}.grid2,.pro{grid-template-columns:1fr}.nav nav a.hide{display:none}}
</style></head>
<body>
<header><div class="wrap nav">
<div class="logo">Poly<span>Edge</span> <small class="muted" style="font-weight:500">by Public Data Desk</small></div>
<nav><a class="hide" href="#scanner">Scanner</a><a class="hide" href="#movers">Movers</a><a class="hide" href="#api">API / MCP</a><a class="btn" href="#pro">Get Pro</a></nav>
</div></header>
<main class="wrap">
<section class="hero">
<div class="live"><span class="dot"></span> LIVE · Polymarket Gamma + CLOB · <span id="upd">loading…</span></div>
<h1>Polymarket arbitrage, mispricing &amp; momentum scanner</h1>
<p>Scans the most active Polymarket events in real time for multi-outcome baskets whose YES prices don't add up to $1, wide bid/ask spreads on high-volume markets, and the biggest 24h probability movers. Every number is pulled live from Polymarket's public APIs.</p>
</section>
<section class="stats" id="stats"></section>

<section class="card" id="scanner">
<h2>Live Arb &amp; Mispricing Scanner <small id="oppcount"></small></h2>
<div id="opps" class="muted">Loading live opportunities…</div>
<div class="locked" id="lockedWrap" style="display:none">
  <div class="blur" id="lockedRows"></div>
  <div class="gate"><div class="box"><b id="lockedN"></b><br><span class="muted">Full real-time list with per-leg order-book depth, net-of-fee edge, REST API &amp; MCP access</span><br><br><a class="btn" href="#pro">Unlock with PolyEdge Pro</a></div></div>
</div>
<p class="muted" style="font-size:12px">Kinds: <span class="tag arb">net arb</span> exhaustive basket with positive edge after taker fees · <span class="tag fee">fees eat edge</span> · <span class="tag dev">mid-sum deviation</span> · <span class="tag inc">incomplete set</span> augmented neg-risk event with unlisted "Other" (not risk-free) · <span class="tag ws">illiquid mid distortion</span> mid sum skewed by missing/wide quotes · <span class="tag ws">wide spread</span>. Informational only, not financial advice.</p>
</section>

<section class="grid2" id="movers">
<div class="card"><h2>24h Volume Leaders</h2><table><thead><tr><th>Event</th><th class="n">24h Vol</th><th class="n">Liquidity</th></tr></thead><tbody id="leaders"><tr><td class="muted">Loading…</td></tr></tbody></table></div>
<div class="card"><h2>24h Biggest Movers</h2><table><thead><tr><th>Market</th><th class="n">Price</th><th class="n">24h Δ</th><th class="n">24h Vol</th></tr></thead><tbody id="moversBody"><tr><td class="muted">Loading…</td></tr></tbody></table></div>
</section>
<section class="card"><h2>Volume Spikes <small>24h volume ≥ 60% of trailing 7-day volume</small></h2><table><thead><tr><th>Market</th><th class="n">Price</th><th class="n">24h Vol</th><th class="n">Share of week</th></tr></thead><tbody id="spikes"><tr><td class="muted">Loading…</td></tr></tbody></table></section>

<section class="card" id="pro">
<h2>PolyEdge Pro — instant API key, paid in Solana USDC</h2>
<div class="pro">
<div class="plan sel" data-tier="monthly" onclick="selTier('monthly')"><div class="muted">Monthly</div><div class="price">$19 <small class="muted">USDC / 30 days</small></div><div class="muted">20,000 API/MCP calls · full scanner · movers · market edge</div></div>
<div class="plan" data-tier="quarterly" onclick="selTier('quarterly')"><div class="muted">Quarterly · save ~14%</div><div class="price">$49 <small class="muted">USDC / 90 days</small></div><div class="muted">75,000 API/MCP calls · same Pro access</div></div>
</div>
<ol>
<li>Send exactly <b id="amt">19</b> USDC (SPL token <span class="mono">${CONFIG.solanaUsdcMint}</span>) on <b>Solana</b> to:</li>
<div class="wallet mono" id="wallet">${wallet}</div>
<li>Copy the transaction signature from your wallet or <a href="https://solscan.io" target="_blank" rel="noopener">Solscan</a>.</li>
<li>Paste it below. We verify the USDC transfer on-chain and issue your key instantly.</li>
</ol>
<input id="sig" placeholder="Solana transaction signature" autocomplete="off">
<input id="email" placeholder="Email (optional, for key recovery support)">
<button class="btn" onclick="claim()">Verify payment &amp; get API key</button>
<div id="claimOut" style="margin-top:10px"></div>
<p class="muted" style="font-size:12px">Prefer pay-per-call? AI agents can pay <b>$0.01–$0.02 per call</b> with the x402 protocol (Solana USDC) — no key needed. Send a saved key as <span class="mono">X-API-Key</span>.</p>
<div id="savedKey" class="muted"></div>
</section>

<section class="card" id="api">
<h2>API &amp; MCP for traders and AI agents</h2>
<table><thead><tr><th>Endpoint</th><th>Access</th><th>What</th></tr></thead><tbody>
<tr><td class="mono">GET /v1/sample</td><td>Free</td><td>Live snapshot: leaders, movers, spikes, top 3 opportunities</td></tr>
<tr><td class="mono">GET /v1/dashboard</td><td>Free</td><td>Data behind this dashboard</td></tr>
<tr><td class="mono">GET /v1/arbs</td><td>Pro key or x402 $0.02</td><td>Full arbitrage &amp; mispricing list (<span class="mono">?limit=&amp;kind=</span>)</td></tr>
<tr><td class="mono">GET /v1/movers</td><td>Pro key or x402 $0.01</td><td>Full movers, volume leaders, volume spikes</td></tr>
<tr><td class="mono">GET /v1/markets/:slug</td><td>Pro key or x402 $0.01</td><td>Market/event edge report with live order book depth</td></tr>
<tr><td class="mono">POST /v1/keys/claim</td><td>Free</td><td>Body <span class="mono">{"txSig":"...","tier":"monthly|quarterly"}</span> → API key</td></tr>
<tr><td class="mono">POST /mcp</td><td>Free + paid tools</td><td>Streamable-HTTP MCP: get_free_polymarket_snapshot, get_live_arbs, get_volume_movers, get_market_edge</td></tr>
</tbody></table>
<pre>curl -H "X-API-Key: pe_live_..." ${baseUrl}/v1/arbs

# MCP client config (Claude, Cursor, etc.)
{ "mcpServers": { "polyedge": { "url": "${baseUrl}/mcp" } } }</pre>
</section>
<p class="muted">Listed on Glama: <a href="https://glama.ai/mcp/connectors/com.onrender.polyedge-4m8z/poly-edge-live-mcp-public-data-desk" rel="noopener">PolyEdge Live MCP (Public Data Desk)</a>. Browse the tools, see the quality score, and test the server online with the MCP Inspector.</p>
<p class="muted"><a href="https://allmcps.com/mcp/polyedge?verify=5ca40732-ab29-4a74-8e27-cb8cb225aa2b"><img src="https://allmcps.com/api/badge/polyedge?style=directory" alt="AllMCPs" height="40" /></a></p>
<footer>PolyEdge by Public Data Desk · Data: Polymarket public APIs · Not affiliated with Polymarket · Informational only, not financial advice · Contact: ${CONFIG.contactEmail}</footer>
</main>
<script>
const $=id=>document.getElementById(id);
const esc=s=>String(s??"").replace(/[&<>"']/g,c=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const usd=v=>v==null?"–":(v>=1e6?"$"+(v/1e6).toFixed(2)+"M":v>=1e3?"$"+(v/1e3).toFixed(1)+"k":"$"+Number(v).toFixed(0));
const pct=v=>v==null?"–":(v*100).toFixed(1)+"¢";
const sgn=v=>v==null?"–":(v>0?"+":"")+(v*100).toFixed(1)+"¢";
const KIND={buy_all_yes_arb:["net arb","arb"],sell_all_yes_arb:["net arb","arb"],gross_arb_eaten_by_fees:["fees eat edge","fee"],mid_sum_deviation:["mid-sum deviation","dev"],incomplete_set_discount:["incomplete set","inc"],illiquid_mid_distortion:["illiquid mid distortion","ws"],wide_spread:["wide spread","ws"]};
let tier="monthly";
function selTier(t){tier=t;document.querySelectorAll(".plan").forEach(p=>p.classList.toggle("sel",p.dataset.tier===t));$("amt").textContent=t==="monthly"?"19":"49";}
function oppHtml(o){
  const k=KIND[o.kind]||[o.kind,""];
  if(o.kind==="wide_spread"){
    return '<div class="opp"><div class="t"><b><a href="'+esc(o.url)+'" target="_blank" rel="noopener">'+esc(o.question)+'</a></b><span class="tag '+k[1]+'">'+k[0]+'</span></div><div class="kv"><span>Bid <b>'+pct(o.bestBid)+'</b></span><span>Ask <b>'+pct(o.bestAsk)+'</b></span><span>Spread <b>'+pct(o.spread)+'</b></span><span>24h vol <b>'+usd(o.volume24hUsd)+'</b></span><span>24h Δ <b class="'+(o.change24h>0?"up":o.change24h<0?"dn":"")+'">'+sgn(o.change24h)+'</b></span></div></div>';
  }
  const buy=o.buyAllYes||{},sell=o.sellAllYes||{};
  const legs=(o.legs||[]).map(l=>'<tr><td>'+esc(l.outcome)+'</td><td class="n">'+pct(l.bestBid)+'</td><td class="n">'+pct(l.mid)+'</td><td class="n">'+pct(l.bestAsk)+'</td><td class="n">'+(l.askSize??"–")+'</td></tr>').join("");
  return '<div class="opp"><div class="t"><b><a href="'+esc(o.url)+'" target="_blank" rel="noopener">'+esc(o.title)+'</a></b><span class="tag '+k[1]+'">'+k[0]+(o.kind==="buy_all_yes_arb"?" · buy all YES":o.kind==="sell_all_yes_arb"?" · sell all YES":"")+'</span></div>'+
   '<div class="kv"><span>Outcomes <b>'+o.outcomes+'</b></span><span>Σ YES mid <b>'+Number(o.sumYesMid).toFixed(3)+'</b></span><span>Σ YES ask <b>'+Number(o.sumYesAsk).toFixed(3)+'</b></span><span>Σ YES bid <b>'+Number(o.sumYesBid).toFixed(3)+'</b></span>'+
   '<span>Buy-all net/set <b class="'+(buy.netEdgePerSet>0?"up":"")+'">'+sgn(buy.netEdgePerSet)+'</b></span><span>Sell-all net/set <b class="'+(sell.netEdgePerSet>0?"up":"")+'">'+sgn(sell.netEdgePerSet)+'</b></span>'+
   (buy.maxSetsAtBestAsk!=null?'<span>Depth at best ask <b>'+buy.maxSetsAtBestAsk+' sets</b></span>':"")+'<span>24h vol <b>'+usd(o.volume24hUsd)+'</b></span></div>'+
   (legs?'<details class="legs"><summary>Per-outcome order book</summary><table><thead><tr><th>Outcome</th><th class="n">Bid</th><th class="n">Mid</th><th class="n">Ask</th><th class="n">Ask size</th></tr></thead><tbody>'+legs+'</tbody></table></details>':"")+'</div>';
}
async function load(){
  try{
    const r=await fetch("/v1/dashboard",{cache:"no-store"});const d=await r.json();
    $("upd").textContent="updated "+new Date(d.generatedAt).toLocaleTimeString()+(d.stale?" (stale)":"");
    const s=d.stats;
    $("stats").innerHTML=[["Events scanned",s.eventsScanned],["Markets scanned",s.marketsScanned],["Multi-outcome events",s.negRiskEventsAnalyzed],["Flagged mispricings",s.multiOutcomeFlagged+s.wideSpreadMarkets],["Net arbs after fees",s.executableNetArbs],["Volume spikes",s.volumeSpikes]].map(x=>'<div class="stat"><b>'+x[1]+'</b><small>'+x[0]+'</small></div>').join("");
    $("oppcount").textContent=d.totalOpportunities+" live opportunities · top 3 free";
    $("opps").innerHTML=d.freeOpportunities.length?d.freeOpportunities.map(oppHtml).join(""):'<span class="muted">No flagged opportunities right now.</span>';
    if(d.lockedOpportunities>0){
      $("lockedWrap").style.display="block";$("lockedN").textContent="+"+d.lockedOpportunities+" more live opportunities locked";
      $("lockedRows").innerHTML=Array.from({length:Math.min(4,d.lockedOpportunities)}).map((_,i)=>'<div class="opp"><div class="t"><b>Locked opportunity #'+(i+4)+' · multi-outcome basket</b><span class="tag">Pro</span></div><div class="kv"><span>Σ YES ask <b>0.9xx</b></span><span>Net/set <b>+0.0xx</b></span><span>Depth <b>xxx sets</b></span><span>24h vol <b>$xx.xk</b></span></div></div>').join("");
    } else $("lockedWrap").style.display="none";
    $("leaders").innerHTML=d.volumeLeaders.map(e=>'<tr><td><a href="'+esc(e.url)+'" target="_blank" rel="noopener">'+esc(e.title)+'</a></td><td class="n">'+usd(e.volume24hUsd)+'</td><td class="n">'+usd(e.liquidityUsd)+'</td></tr>').join("");
    $("moversBody").innerHTML=d.movers.map(m=>'<tr><td><a href="'+esc(m.url)+'" target="_blank" rel="noopener">'+esc(m.question)+'</a></td><td class="n">'+pct(m.price)+'</td><td class="n '+(m.change24h>0?"up":"dn")+'">'+sgn(m.change24h)+'</td><td class="n">'+usd(m.volume24hUsd)+'</td></tr>').join("");
    $("spikes").innerHTML=d.volumeSpikes.length?d.volumeSpikes.map(m=>'<tr><td><a href="'+esc(m.url)+'" target="_blank" rel="noopener">'+esc(m.question)+'</a></td><td class="n">'+pct(m.price)+'</td><td class="n">'+usd(m.volume24hUsd)+'</td><td class="n">'+(m.share24hOfWeek*100).toFixed(0)+'%</td></tr>').join(""):'<tr><td class="muted">No volume spikes right now.</td></tr>';
  }catch(e){$("upd").textContent="refresh failed, retrying…";}
}
async function claim(){
  const txSig=$("sig").value.trim();const email=$("email").value.trim();
  $("claimOut").innerHTML='<span class="muted">Verifying on Solana…</span>';
  try{
    const r=await fetch("/v1/keys/claim",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({txSig,tier,email:email||undefined})});
    const j=await r.json();
    if(r.ok&&j.apiKey){try{localStorage.setItem("polyedge_key",j.apiKey)}catch{}
      $("claimOut").innerHTML='<b class="up">Payment verified. Your PolyEdge Pro key:</b><div class="wallet mono">'+esc(j.apiKey)+'</div><span class="muted">'+esc(j.tierName)+' · expires '+esc(j.expiresAt)+' · quota '+j.quotaTotal+' calls. Save it now.</span>';
    } else $("claimOut").innerHTML='<b class="dn">'+esc(j.error||"Claim failed")+'</b>';
  }catch(e){$("claimOut").innerHTML='<b class="dn">Network error</b>';}
}
try{const k=localStorage.getItem("polyedge_key");if(k)$("savedKey").innerHTML='Saved key on this device: <span class="mono">'+esc(k)+'</span>';}catch{}
load();setInterval(load,30000);
</script>
</body></html>`;
}
