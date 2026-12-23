import crypto from "node:crypto";
import zlib from "node:zlib";
import fs from "node:fs";
import path from "node:path";
import { CONFIG } from "./config.js";
import { extractUsdcDeltaFromTx } from "./keys.js";

export const N8N_PRO_PACK = {
  id: "n8n-pro",
  name: "Public Data Desk Financial & B2B Intelligence n8n Pro Pack",
  priceUsd: 39,
  amountAtomic: 39_000_000,
  currency: "USDC",
  network: "Solana mainnet",
  contents: [
    "workflows/01-sec-form4-insider-alerts.json — SEC Form 4 cluster-buy & C-suite insider alerts (Slack, Discord, Google Sheets)",
    "workflows/02-sec-8k-material-events-ai-brief.json — SEC 8-K material events decoder + LLM executive brief",
    "workflows/03-b2b-company-enrichment-pipeline.json — B2B company enrichment + email verification + lead scoring",
    "workflows/04-podcast-to-newsletter-ai-pipeline.json — Podcast RSS -> transcription -> newsletter/social drafts",
    "workflows/05-competitor-hiring-signal-tracker.json — Greenhouse/Lever/Ashby hiring-signal tracker",
    "mcp/claude_desktop_config.json + mcp/cursor_mcp.json — drop-in Claude Desktop & Cursor MCP configs",
    "cli/pdd_intel.py — standalone Python CLI",
    "schema.sql, SETUP.md, .env.example"
  ]
};

const EXCLUDED = new Set(["LISTING-COPY.md"]);
const DOWNLOAD_TTL_MS = 7 * 24 * 3600 * 1000;

export function getPackDir() {
  if (process.env.N8N_PRO_PACK_DIR === "-") return null; // force env-delivered pack (testing / hosts without packs on disk)
  const candidates = [
    process.env.N8N_PRO_PACK_DIR,
    new URL("../packs/n8n-pro", import.meta.url).pathname,
    "/cursor/stores/store-e79c7759-1b37-4412-9842-f738fb300c50/products/n8n-mcp-intel-pack"
  ].filter(Boolean);
  return candidates.find((d) => fs.existsSync(d)) || null;
}

function listPackFiles(dir, prefix = "") {
  const out = [];
  for (const entry of fs.readdirSync(dir, { withFileTypes: true }).sort((a, b) => a.name.localeCompare(b.name))) {
    const rel = prefix ? `${prefix}/${entry.name}` : entry.name;
    if (!prefix && EXCLUDED.has(entry.name)) continue;
    if (entry.isDirectory()) out.push(...listPackFiles(path.join(dir, entry.name), rel));
    else if (entry.isFile()) out.push({ name: rel, data: fs.readFileSync(path.join(dir, entry.name)) });
  }
  return out;
}

// ---- Minimal ZIP writer (store method, no dependencies) ----
const CRC_TABLE = (() => {
  const t = new Uint32Array(256);
  for (let n = 0; n < 256; n++) {
    let c = n;
    for (let k = 0; k < 8; k++) c = c & 1 ? 0xedb88320 ^ (c >>> 1) : c >>> 1;
    t[n] = c >>> 0;
  }
  return t;
})();
function crc32(buf) {
  let c = 0xffffffff;
  for (let i = 0; i < buf.length; i++) c = CRC_TABLE[(c ^ buf[i]) & 0xff] ^ (c >>> 8);
  return (c ^ 0xffffffff) >>> 0;
}

export function buildZip(files, rootName = "public-data-desk-n8n-pro-pack") {
  const locals = [];
  const centrals = [];
  let offset = 0;
  for (const f of files) {
    const name = Buffer.from(`${rootName}/${f.name}`, "utf8");
    const crc = crc32(f.data);
    const lh = Buffer.alloc(30);
    lh.writeUInt32LE(0x04034b50, 0);
    lh.writeUInt16LE(20, 4);
    lh.writeUInt16LE(0x0800, 6); // UTF-8 names
    lh.writeUInt16LE(0, 8); // store
    lh.writeUInt16LE(0, 10);
    lh.writeUInt16LE(0x5a21, 12); // 2025-01-01ish date
    lh.writeUInt32LE(crc, 14);
    lh.writeUInt32LE(f.data.length, 18);
    lh.writeUInt32LE(f.data.length, 22);
    lh.writeUInt16LE(name.length, 26);
    lh.writeUInt16LE(0, 28);
    const ch = Buffer.alloc(46);
    ch.writeUInt32LE(0x02014b50, 0);
    ch.writeUInt16LE(20, 4);
    ch.writeUInt16LE(20, 6);
    ch.writeUInt16LE(0x0800, 8);
    ch.writeUInt16LE(0, 10);
    ch.writeUInt16LE(0, 12);
    ch.writeUInt16LE(0x5a21, 14);
    ch.writeUInt32LE(crc, 16);
    ch.writeUInt32LE(f.data.length, 20);
    ch.writeUInt32LE(f.data.length, 24);
    ch.writeUInt16LE(name.length, 28);
    ch.writeUInt32LE(offset, 42);
    locals.push(lh, name, f.data);
    centrals.push(ch, name);
    offset += lh.length + name.length + f.data.length;
  }
  const cd = Buffer.concat(centrals);
  const end = Buffer.alloc(22);
  end.writeUInt32LE(0x06054b50, 0);
  end.writeUInt16LE(files.length, 8);
  end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(cd.length, 12);
  end.writeUInt32LE(offset, 16);
  return Buffer.concat([...locals, cd, end]);
}

// ---- Minimal ZIP reader (store + deflate) for env-delivered packs ----
export function readZipEntries(buf) {
  const files = [];
  let eocd = -1;
  for (let i = buf.length - 22; i >= Math.max(0, buf.length - 65557); i--) {
    if (buf.readUInt32LE(i) === 0x06054b50) { eocd = i; break; }
  }
  if (eocd < 0) throw new Error("invalid zip: no EOCD");
  const count = buf.readUInt16LE(eocd + 10);
  let p = buf.readUInt32LE(eocd + 16);
  for (let n = 0; n < count; n++) {
    if (buf.readUInt32LE(p) !== 0x02014b50) throw new Error("invalid zip: bad central dir");
    const method = buf.readUInt16LE(p + 10);
    const csize = buf.readUInt32LE(p + 20);
    const nameLen = buf.readUInt16LE(p + 28);
    const extraLen = buf.readUInt16LE(p + 30);
    const commentLen = buf.readUInt16LE(p + 32);
    const lho = buf.readUInt32LE(p + 42);
    const name = buf.subarray(p + 46, p + 46 + nameLen).toString("utf8");
    p += 46 + nameLen + extraLen + commentLen;
    if (name.endsWith("/")) continue;
    const lNameLen = buf.readUInt16LE(lho + 26);
    const lExtraLen = buf.readUInt16LE(lho + 28);
    const start = lho + 30 + lNameLen + lExtraLen;
    const comp = buf.subarray(start, start + csize);
    let data;
    if (method === 0) data = Buffer.from(comp);
    else if (method === 8) data = zlib.inflateRawSync(comp);
    else throw new Error(`unsupported zip method ${method}`);
    files.push({ name, data });
  }
  return files;
}

/** Fallback: pack zip delivered via N8N_PRO_PACK_B64 env var (base64-encoded .zip), for hosts where packs/ is not on disk. */
export function getEnvPackZip() {
  const raw = process.env.N8N_PRO_PACK_B64;
  if (!raw || !raw.trim()) return null;
  try {
    const buf = Buffer.from(raw.replace(/\s+/g, ""), "base64");
    if (buf.length < 4 || buf.readUInt32LE(0) !== 0x04034b50) return null;
    return buf;
  } catch {
    return null;
  }
}

export function isPackAvailable() {
  return Boolean(getPackDir() || getEnvPackZip());
}

export function buildPackZip() {
  const dir = getPackDir();
  if (dir) return buildZip(listPackFiles(dir));
  return getEnvPackZip();
}

export function buildPackJsonBundle() {
  const dir = getPackDir();
  if (!dir) {
    const zip = getEnvPackZip();
    if (!zip) return null;
    try {
      const files = {};
      for (const f of readZipEntries(zip)) {
        const rel = f.name.replace(/^[^/]+\//, "");
        if (!rel || EXCLUDED.has(rel)) continue;
        files[rel] = f.data.toString("utf8");
      }
      return { pack: N8N_PRO_PACK.id, name: N8N_PRO_PACK.name, fileCount: Object.keys(files).length, files };
    } catch {
      return null;
    }
  }
  const files = {};
  for (const f of listPackFiles(dir)) files[f.name] = f.data.toString("utf8");
  return { pack: N8N_PRO_PACK.id, name: N8N_PRO_PACK.name, fileCount: Object.keys(files).length, files };
}

// ---- Persistent stores (shared claimed-tx registry with API key claims) ----
function keysStorePath() {
  return path.join(CONFIG.dataDir, "keys.json");
}
function readKeysStore() {
  try {
    return JSON.parse(fs.readFileSync(keysStorePath(), "utf8"));
  } catch {
    return { keys: {}, claimedTxSigs: {} };
  }
}
function writeJsonAtomic(file, obj) {
  fs.mkdirSync(path.dirname(file), { recursive: true });
  const tmp = `${file}.tmp.${process.pid}.${crypto.randomBytes(4).toString("hex")}`;
  fs.writeFileSync(tmp, JSON.stringify(obj, null, 2));
  fs.renameSync(tmp, file);
}
function packsStorePath() {
  return path.join(CONFIG.dataDir, "pack-claims.json");
}
function readPacksStore() {
  try {
    return JSON.parse(fs.readFileSync(packsStorePath(), "utf8"));
  } catch {
    return { claims: {} };
  }
}

function getDownloadSecret() {
  if (process.env.FILINGPULSE_DOWNLOAD_SECRET) return process.env.FILINGPULSE_DOWNLOAD_SECRET;
  const file = path.join(CONFIG.dataDir, ".download-secret");
  if (fs.existsSync(file)) return fs.readFileSync(file, "utf8").trim();
  const secret = crypto.randomBytes(32).toString("hex");
  fs.mkdirSync(CONFIG.dataDir, { recursive: true });
  fs.writeFileSync(file, secret, { mode: 0o600 });
  return secret;
}

const b64u = (buf) => Buffer.from(buf).toString("base64url");

export function signDownloadToken(orderId, expiresAt = Date.now() + DOWNLOAD_TTL_MS) {
  const payload = b64u(JSON.stringify({ o: orderId, p: N8N_PRO_PACK.id, e: expiresAt }));
  const sig = b64u(crypto.createHmac("sha256", getDownloadSecret()).update(payload).digest());
  return { token: `${payload}.${sig}`, expiresAt: new Date(expiresAt).toISOString() };
}

export function verifyDownloadToken(token) {
  const [payload, sig] = String(token || "").split(".");
  if (!payload || !sig) return { ok: false, reason: "malformed_token" };
  const expected = b64u(crypto.createHmac("sha256", getDownloadSecret()).update(payload).digest());
  const a = Buffer.from(sig);
  const b = Buffer.from(expected);
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) return { ok: false, reason: "bad_signature" };
  let data;
  try {
    data = JSON.parse(Buffer.from(payload, "base64url").toString("utf8"));
  } catch {
    return { ok: false, reason: "malformed_token" };
  }
  if (data.p !== N8N_PRO_PACK.id) return { ok: false, reason: "wrong_pack" };
  if (Date.now() > Number(data.e)) return { ok: false, reason: "token_expired" };
  // Render free instances have an ephemeral disk: the claim record may vanish on restart/redeploy,
  // but the HMAC signature + expiry still prove this token was issued after a verified payment.
  const claim = readPacksStore().claims[data.o];
  if (!claim && !process.env.FILINGPULSE_DOWNLOAD_SECRET) return { ok: false, reason: "unknown_order" };
  return { ok: true, orderId: data.o };
}

// In-process lock so two concurrent claims of the same signature can't both pass the replay check.
const inFlight = new Set();

export async function verifyAndClaimPack({ txSig, rpcFetch = fetch }) {
  const cleanSig = String(txSig || "").trim();
  if (!/^[1-9A-HJ-NP-Za-km-z]{64,96}$/.test(cleanSig)) {
    return { ok: false, status: 400, error: "Invalid Solana transaction signature format." };
  }
  const alreadyClaimed = () => {
    const ks = readKeysStore();
    if (ks.claimedTxSigs?.[cleanSig]) return ks.claimedTxSigs[cleanSig];
    const ps = readPacksStore();
    return ps.claims[cleanSig] || null;
  };
  if (alreadyClaimed() || inFlight.has(cleanSig)) {
    return { ok: false, status: 409, error: "This Solana transaction signature has already been claimed." };
  }
  inFlight.add(cleanSig);
  try {
    let txResult;
    try {
      const rpcRes = await rpcFetch(CONFIG.solanaRpcUrl, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          jsonrpc: "2.0",
          id: 1,
          method: "getTransaction",
          params: [cleanSig, { encoding: "jsonParsed", maxSupportedTransactionVersion: 0, commitment: "confirmed" }]
        }),
        signal: AbortSignal.timeout(15000)
      });
      const rpcJson = await rpcRes.json().catch(() => null);
      txResult = rpcJson?.result;
    } catch {
      return { ok: false, status: 502, error: "Solana RPC unavailable; retry in a moment." };
    }
    if (!txResult) {
      return { ok: false, status: 404, error: "Transaction not found or not yet confirmed on Solana mainnet." };
    }
    const check = extractUsdcDeltaFromTx(txResult);
    if (!check.ok || check.deltaAtomic < N8N_PRO_PACK.amountAtomic) {
      return {
        ok: false,
        status: 402,
        error: `Insufficient USDC transfer to ${CONFIG.payToSolana}. Expected at least ${N8N_PRO_PACK.priceUsd} USDC (${N8N_PRO_PACK.amountAtomic} atomic), observed ${check.deltaAtomic}.`,
        observedAtomic: check.deltaAtomic,
        requiredAtomic: N8N_PRO_PACK.amountAtomic
      };
    }
    if (alreadyClaimed()) {
      return { ok: false, status: 409, error: "This Solana transaction signature has already been claimed." };
    }
    // Record in the shared claimed-tx registry so the same payment can't also mint an API key.
    const ks = readKeysStore();
    ks.keys ||= {};
    ks.claimedTxSigs ||= {};
    const claimedAt = new Date().toISOString();
    ks.claimedTxSigs[cleanSig] = { product: "pack:n8n-pro", claimedAt, amountAtomic: check.deltaAtomic };
    writeJsonAtomic(keysStorePath(), ks);
    const ps = readPacksStore();
    ps.claims[cleanSig] = { claimedAt, amountAtomic: check.deltaAtomic, downloads: 0 };
    writeJsonAtomic(packsStorePath(), ps);
    return { ok: true, status: 201, orderId: cleanSig, amountAtomic: check.deltaAtomic };
  } finally {
    inFlight.delete(cleanSig);
  }
}

/** Re-issue a download token for an already-claimed pack purchase (same txSig proves ownership). */
export function reissueDownloadToken(txSig) {
  const cleanSig = String(txSig || "").trim();
  if (!readPacksStore().claims[cleanSig]) return null;
  return signDownloadToken(cleanSig);
}

export function recordDownload(orderId) {
  const ps = readPacksStore();
  if (ps.claims[orderId]) {
    ps.claims[orderId].downloads = (ps.claims[orderId].downloads || 0) + 1;
    ps.claims[orderId].lastDownloadAt = new Date().toISOString();
    writeJsonAtomic(packsStorePath(), ps);
  }
}

export function packDetails(baseUrl) {
  return {
    pack: N8N_PRO_PACK.id,
    name: N8N_PRO_PACK.name,
    price: `${N8N_PRO_PACK.priceUsd} USDC`,
    priceUsd: N8N_PRO_PACK.priceUsd,
    amountAtomic: N8N_PRO_PACK.amountAtomic,
    payment: {
      network: N8N_PRO_PACK.network,
      asset: "USDC (SPL)",
      usdcMint: CONFIG.solanaUsdcMint,
      payTo: CONFIG.payToSolana,
      minimumAmount: N8N_PRO_PACK.priceUsd
    },
    howToBuy: [
      `1. Send at least ${N8N_PRO_PACK.priceUsd} USDC (Solana SPL mint ${CONFIG.solanaUsdcMint}) to ${CONFIG.payToSolana}.`,
      `2. POST ${baseUrl}/v1/packs/n8n-pro/claim with JSON {"txSig":"<your Solana transaction signature>"}.`,
      "3. Open the returned downloadUrl to get the .zip instantly (valid 7 days; save the link)."
    ],
    claimEndpoint: `${baseUrl}/v1/packs/n8n-pro/claim`,
    contents: N8N_PRO_PACK.contents,
    packAvailable: isPackAvailable()
  };
}

export function renderPackHtml(baseUrl) {
  const d = packDetails(baseUrl);
  const esc = (s) => String(s).replace(/&/g, "&amp;").replace(/</g, "&lt;");
  return `<!doctype html>
<html lang="en"><head><meta charset="utf-8" /><meta name="viewport" content="width=device-width,initial-scale=1" />
<title>${esc(d.name)} — $39 USDC</title>
<style>
 body{margin:0;font-family:ui-sans-serif,system-ui,sans-serif;background:#071019;color:#e8f1f8;line-height:1.55}
 .wrap{max-width:860px;margin:0 auto;padding:36px 20px 72px}
 a{color:#38bdf8} code,pre{font-family:ui-monospace,Menlo,monospace;font-size:13px}
 pre{background:#050b12;border:1px solid #1e3348;border-radius:10px;padding:14px;overflow:auto;color:#cfe8ff}
 .card{background:#0e1b29;border:1px solid #1e3348;border-radius:12px;padding:20px;margin:18px 0}
 .price{font-size:34px;font-weight:800;color:#18d2b4}
 .muted{color:#8fa9bf} input,button{font-size:15px;padding:10px;border-radius:8px;border:1px solid #1e3348}
 input{width:100%;background:#050b12;color:#e8f1f8} button{background:#18d2b4;color:#04151c;font-weight:700;cursor:pointer;margin-top:10px}
</style></head><body><div class="wrap">
<p><a href="${baseUrl}/">&larr; FilingPulse</a></p>
<h1>${esc(d.name)}</h1>
<div class="price">$39 USDC <span class="muted" style="font-size:15px">one-time · Solana</span></div>
<div class="card"><h3>What's inside</h3><ul>${d.contents.map((c) => `<li>${esc(c)}</li>`).join("")}</ul></div>
<div class="card"><h3>Buy &amp; instant download</h3>
<ol>
<li>Send <strong>at least 39 USDC</strong> (Solana SPL mint <code>${CONFIG.solanaUsdcMint}</code>) to:<br/><code>${CONFIG.payToSolana}</code></li>
<li>Paste your Solana transaction signature below and click <strong>Claim download</strong>.</li>
</ol>
<input id="sig" placeholder="Solana transaction signature" />
<button onclick="claim()">Claim download</button>
<pre id="out" style="display:none"></pre>
<pre>curl -X POST ${baseUrl}/v1/packs/n8n-pro/claim -H "Content-Type: application/json" -d '{"txSig":"&lt;YOUR_SOLANA_TX_SIGNATURE&gt;"}'</pre>
<p class="muted">Save your download link (valid 7 days). Lost it? Email support with your transaction signature.</p>
</div>
<p class="muted">Support: ${CONFIG.contactEmail}</p>
</div>
<script>
async function post(body){const r=await fetch("/v1/packs/n8n-pro/claim",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});return [r.status,await r.json()];}
function show(s,j){const o=document.getElementById("out");o.style.display="block";o.textContent="HTTP "+s+"\n"+JSON.stringify(j,null,2);if(j.downloadUrl){const a=document.createElement("a");a.href=j.downloadUrl;a.textContent="Download .zip";o.appendChild(document.createElement("br"));o.appendChild(a);}}
async function claim(){show(...await post({txSig:document.getElementById("sig").value.trim()}));}
</script></body></html>`;
}
