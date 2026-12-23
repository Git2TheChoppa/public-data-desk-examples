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
  return {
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
}

export async function build402Payload({ resourceUrl, amountAtomic, description, endpointKey = null }) {
  const requirements = await buildPaymentRequirements({ resourceUrl, amountAtomic, description });
  const body = {
    x402Version: 2,
    error: "Payment Required",
    accepts: [requirements],
    alternatives: {
      apiKeyHeader: "X-API-Key: fp_live_...",
      claimMonthlyKeyUrl: `${CONFIG.publicBaseUrl}/v1/keys/claim`,
      pricingUrl: `${CONFIG.publicBaseUrl}/v1/pricing`,
      freeSampleUrl: `${CONFIG.publicBaseUrl}/v1/sample`
    },
    // PayAI Bazaar discovery declaration (x402 v2 extensions.bazaar + resource metadata)
    ...(endpointKey ? buildBazaarDiscovery(endpointKey, { description }, resourceUrl) : {})
  };
  const headerValue = Buffer.from(JSON.stringify(body), "utf8").toString("base64");
  return { body, headerValue, requirements };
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

export async function verifyAndSettleX402(paymentHeaderRaw, requirements) {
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

  const x402Version = paymentPayload?.x402Version || 2;
  const reqBody = {
    x402Version,
    paymentPayload,
    paymentRequirements: requirements
  };

  // Step 1: Verify with PayAI Facilitator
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

  // Step 2: Settle with PayAI Facilitator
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

  logRevenue({
    rail: "x402-solana-usdc",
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
