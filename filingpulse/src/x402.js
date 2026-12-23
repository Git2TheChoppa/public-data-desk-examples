import fs from "node:fs";
import path from "node:path";
import { CONFIG } from "./config.js";
import { buildBazaarDiscovery } from "./bazaar.js";

let cachedFeePayer = CONFIG.defaultFeePayer;
let feePayerFetchedAt = 0;

export async function getPayaiFeePayer() {
  if (Date.now() - feePayerFetchedAt < 10 * 60 * 1000 && cachedFeePayer) {
    return cachedFeePayer;
  }
  try {
    const res = await fetch(`${CONFIG.payaiFacilitatorUrl}/supported`, {
      signal: AbortSignal.timeout(5000)
    });
    if (res.ok) {
      const data = await res.json();
      const solKind = (data.kinds || []).find(
        (k) => k.x402Version === 2 && k.scheme === "exact" && k.network === CONFIG.solanaNetworkV2
      );
      if (solKind?.extra?.feePayer) {
        cachedFeePayer = solKind.extra.feePayer;
        feePayerFetchedAt = Date.now();
      }
    }
  } catch {
    // Keep last known / default PayAI feePayer
  }
  return cachedFeePayer;
}

export async function buildPaymentRequirements({ resourceUrl, amountAtomic, description }) {
  const feePayer = await getPayaiFeePayer();
  const baseReq = {
    scheme: "exact",
    network: CONFIG.baseNetworkV2,
    amount: String(amountAtomic),
    maxAmountRequired: String(amountAtomic),
    resource: resourceUrl,
    description,
    mimeType: "application/json",
    payTo: CONFIG.payToBase,
    maxTimeoutSeconds: 60,
    asset: CONFIG.baseUsdcContract,
    extra: {
      name: "USD Coin",
      version: "2"
    }
  };
  const solanaReq = {
    scheme: "exact",
    network: CONFIG.solanaNetworkV2,
    amount: String(amountAtomic),
    maxAmountRequired: String(amountAtomic),
    resource: resourceUrl,
    description,
    mimeType: "application/json",
    payTo: CONFIG.payToSolana,
    maxTimeoutSeconds: 60,
    asset: CONFIG.solanaUsdcMint,
    extra: {
      feePayer
    }
  };
  return [baseReq, solanaReq];
}

export async function build402Payload({ baseUrl = CONFIG.publicBaseUrl, resourceUrl, amountAtomic, description, endpointKey = null }) {
  const requirements = await buildPaymentRequirements({ resourceUrl, amountAtomic, description });
  const body = {
    x402Version: 2,
    error: "Payment Required",
    accepts: requirements,
    alternatives: {
      apiKeyHeader: "X-API-Key: fp_live_...",
      claimMonthlyKeyUrl: `${baseUrl}/v1/keys/claim`,
      pricingUrl: `${baseUrl}/v1/pricing`,
      freeSampleUrl: `${baseUrl}/v1/sample`
    },
    // x402 v2 Bazaar discovery declaration (extensions.bazaar + resource metadata)
    ...(endpointKey ? buildBazaarDiscovery(endpointKey, { description }, resourceUrl) : {})
  };
  const headerValue = Buffer.from(JSON.stringify(body), "utf8").toString("base64");
  return { body, headerValue, requirements };
}

function selectMatchingRequirement(paymentPayload, requirementsOrList) {
  const list = Array.isArray(requirementsOrList) ? requirementsOrList : [requirementsOrList];
  const net = String(paymentPayload?.accepted?.network || paymentPayload?.network || "").toLowerCase();
  if (net) {
    const exact = list.find((r) => String(r.network).toLowerCase() === net);
    if (exact) return exact;
    if (net === "base" || net === "eip155:8453") {
      const baseMatch = list.find((r) => r.network === CONFIG.baseNetworkV2);
      if (baseMatch) return baseMatch;
    }
    if (net === "solana" || net.startsWith("solana:")) {
      const solMatch = list.find((r) => r.network === CONFIG.solanaNetworkV2);
      if (solMatch) return solMatch;
    }
  }
  if (paymentPayload?.payload?.authorization || String(paymentPayload?.payload?.signature || "").startsWith("0x")) {
    return list.find((r) => r.network === CONFIG.baseNetworkV2) || list[0];
  }
  if (paymentPayload?.payload?.transaction) {
    return list.find((r) => r.network === CONFIG.solanaNetworkV2) || list[0];
  }
  return list[0];
}

function logRevenue(entry) {
  try {
    fs.mkdirSync(CONFIG.dataDir, { recursive: true });
    const file = path.join(CONFIG.dataDir, "revenue-ledger.json");
    let rows = [];
    if (fs.existsSync(file)) {
      rows = JSON.parse(fs.readFileSync(file, "utf8"));
    }
    rows.push({ ...entry, recordedAt: new Date().toISOString() });
    fs.writeFileSync(file, JSON.stringify(rows, null, 2));
  } catch {
    // Non-fatal logging failure
  }
}

export async function verifyAndSettleX402(paymentHeaderRaw, requirementsOrList) {
  let paymentPayload;
  try {
    const decoded = Buffer.from(paymentHeaderRaw, "base64").toString("utf8");
    paymentPayload = JSON.parse(decoded);
  } catch {
    try {
      paymentPayload = JSON.parse(paymentHeaderRaw);
    } catch {
      return { ok: false, reason: "invalid_payment_header", message: "Could not decode PAYMENT-SIGNATURE / X-PAYMENT header" };
    }
  }

  const requirements = selectMatchingRequirement(paymentPayload, requirementsOrList);
  const x402Version = paymentPayload?.x402Version || 2;
  const reqBody = {
    x402Version,
    paymentPayload,
    paymentRequirements: requirements
  };

  // Step 1: Verify with Facilitator (PayAI supports both Base eip155:8453 and Solana)
  const verifyRes = await fetch(`${CONFIG.payaiFacilitatorUrl}/verify`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(reqBody),
    signal: AbortSignal.timeout(15000)
  });
  const verifyJson = await verifyRes.json().catch(() => ({ isValid: false, invalidReason: "bad_facilitator_response" }));
  if (!verifyRes.ok || !verifyJson.isValid) {
    return {
      ok: false,
      reason: verifyJson.invalidReason || "verification_failed",
      message: verifyJson.invalidMessage || "Payment verification failed"
    };
  }

  // Step 2: Settle with Facilitator
  const settleRes = await fetch(`${CONFIG.payaiFacilitatorUrl}/settle`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(reqBody),
    signal: AbortSignal.timeout(25000)
  });
  const settleJson = await settleRes.json().catch(() => ({ success: false, errorReason: "bad_settle_response" }));
  if (!settleRes.ok || !settleJson.success) {
    return {
      ok: false,
      reason: settleJson.errorReason || "settlement_failed",
      message: settleJson.errorMessage || "Payment settlement failed"
    };
  }

  const isBase = String(requirements.network).startsWith("eip155:");
  logRevenue({
    rail: isBase ? "x402-base-usdc" : "x402-solana-usdc",
    network: settleJson.network || requirements.network,
    amountAtomic: requirements.amount,
    payer: settleJson.payer || null,
    transaction: settleJson.transaction || null,
    resource: requirements.resource
  });

  return {
    ok: true,
    receipt: settleJson,
    receiptHeader: Buffer.from(JSON.stringify(settleJson), "utf8").toString("base64")
  };
}
