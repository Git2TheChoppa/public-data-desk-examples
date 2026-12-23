import crypto from "node:crypto";
import fs from "node:fs";
import path from "node:path";
import { CONFIG } from "./config.js";

function getStorePath() {
  return path.join(CONFIG.dataDir, "keys.json");
}

function readStore() {
  const file = getStorePath();
  if (!fs.existsSync(file)) {
    return { keys: {}, claimedTxSigs: {} };
  }
  try {
    return JSON.parse(fs.readFileSync(file, "utf8"));
  } catch {
    return { keys: {}, claimedTxSigs: {} };
  }
}

function writeStore(store) {
  fs.mkdirSync(CONFIG.dataDir, { recursive: true });
  const file = getStorePath();
  const tmp = `${file}.tmp.${process.pid}`;
  fs.writeFileSync(tmp, JSON.stringify(store, null, 2));
  fs.renameSync(tmp, file);
}

export function issueKeyDirect({ tierKey, txSig = null, email = null, customQuota = null }) {
  const tier = CONFIG.tiers[tierKey];
  if (!tier) throw new Error(`Unknown tier: ${tierKey}`);
  const store = readStore();
  if (txSig && store.claimedTxSigs[txSig]) {
    throw new Error("Transaction signature already claimed");
  }
  const apiKey = `fp_live_${crypto.randomBytes(20).toString("hex")}`;
  const now = Date.now();
  const expiresAt = new Date(now + tier.durationDays * 86400 * 1000).toISOString();
  const record = {
    tier: tierKey,
    tierName: tier.name,
    quotaTotal: customQuota ?? tier.monthlyQuota,
    quotaUsed: 0,
    email: email || null,
    txSig: txSig || null,
    createdAt: new Date(now).toISOString(),
    expiresAt
  };
  store.keys[apiKey] = record;
  if (txSig) {
    store.claimedTxSigs[txSig] = { apiKeyPrefix: apiKey.slice(0, 14), claimedAt: record.createdAt, tier: tierKey };
  }
  writeStore(store);
  return { apiKey, ...record };
}

export function validateAndConsumeKey(apiKey) {
  if (!apiKey || !apiKey.startsWith("fp_live_")) {
    return { valid: false, reason: "invalid_key_format" };
  }
  const store = readStore();
  const rec = store.keys[apiKey];
  if (!rec) return { valid: false, reason: "key_not_found" };
  if (Date.now() > Date.parse(rec.expiresAt)) {
    return { valid: false, reason: "key_expired", expiresAt: rec.expiresAt };
  }
  if (rec.quotaUsed >= rec.quotaTotal) {
    return { valid: false, reason: "quota_exceeded", quotaTotal: rec.quotaTotal };
  }
  rec.quotaUsed += 1;
  rec.lastUsedAt = new Date().toISOString();
  writeStore(store);
  return {
    valid: true,
    tier: rec.tier,
    remaining: rec.quotaTotal - rec.quotaUsed,
    expiresAt: rec.expiresAt
  };
}

export function extractUsdcDeltaFromTx(txResult, { recipient = CONFIG.payToSolana, mint = CONFIG.solanaUsdcMint } = {}) {
  if (!txResult || !txResult.meta || txResult.meta.err !== null) {
    return { ok: false, reason: "tx_failed_or_missing", deltaAtomic: 0 };
  }
  const pre = txResult.meta.preTokenBalances || [];
  const post = txResult.meta.postTokenBalances || [];

  const sumForOwner = (balances) =>
    balances
      .filter((b) => b.mint === mint && b.owner === recipient)
      .reduce((acc, b) => acc + BigInt(b.uiTokenAmount?.amount || "0"), 0n);

  const delta = sumForOwner(post) - sumForOwner(pre);
  return {
    ok: delta > 0n,
    deltaAtomic: Number(delta),
    reason: delta > 0n ? null : "no_usdc_transfer_to_recipient"
  };
}

export async function verifyAndClaimSolanaKey({ txSig, tierKey, email = null, rpcFetch = fetch }) {
  const tier = CONFIG.tiers[tierKey];
  if (!tier) {
    return { ok: false, status: 400, error: "Invalid tier. Choose starter, pro, or quant." };
  }
  const cleanSig = String(txSig || "").trim();
  if (!/^[1-9A-HJ-NP-Za-km-z]{64,96}$/.test(cleanSig)) {
    return { ok: false, status: 400, error: "Invalid Solana transaction signature format." };
  }

  const store = readStore();
  if (store.claimedTxSigs[cleanSig]) {
    return { ok: false, status: 409, error: "This Solana transaction signature has already been claimed." };
  }

  const rpcRes = await rpcFetch(CONFIG.solanaRpcUrl, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      jsonrpc: "2.0",
      id: 1,
      method: "getTransaction",
      params: [cleanSig, { encoding: "jsonParsed", maxSupportedTransactionVersion: 0, commitment: "confirmed" }]
    })
  });
  const rpcJson = await rpcRes.json().catch(() => null);
  const txResult = rpcJson?.result;
  if (!txResult) {
    return { ok: false, status: 404, error: "Transaction not found or not yet confirmed on Solana mainnet." };
  }

  const check = extractUsdcDeltaFromTx(txResult);
  if (!check.ok || check.deltaAtomic < tier.amountAtomic) {
    return {
      ok: false,
      status: 402,
      error: `Insufficient USDC transfer to ${CONFIG.payToSolana}. Expected at least ${tier.priceUsd} USDC (${tier.amountAtomic} atomic), observed ${check.deltaAtomic}.`,
      observedAtomic: check.deltaAtomic,
      requiredAtomic: tier.amountAtomic
    };
  }

  const issued = issueKeyDirect({ tierKey, txSig: cleanSig, email });
  return { ok: true, status: 201, key: issued };
}
