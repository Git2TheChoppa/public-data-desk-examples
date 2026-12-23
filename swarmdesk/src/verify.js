import { CONFIG } from "./config.js";

const ERC20_TRANSFER_TOPIC = "0xddf252ad1be2c89b69c2b068fc378daa952ba7f163c4a11628f55a4df523b3ef";

async function rpcPost(url, payload, timeoutMs = 8000) {
  const ctrl = new AbortController();
  const timer = setTimeout(() => ctrl.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(payload),
      signal: ctrl.signal
    });
    if (!res.ok) throw new Error(`RPC HTTP ${res.status}`);
    return await res.json();
  } finally {
    clearTimeout(timer);
  }
}

export async function verifySolanaUsdcTx(signature, minAmountUsdc = CONFIG.featuredPriceUsdc) {
  const sig = String(signature || "").trim();
  if (!/^[1-9A-HJ-NP-Za-km-z]{64,96}$/.test(sig)) {
    return { verified: false, status: "invalid_format", reason: "Invalid Solana transaction signature format" };
  }
  try {
    const data = await rpcPost(CONFIG.rpc.solana, {
      jsonrpc: "2.0",
      id: 1,
      method: "getTransaction",
      params: [sig, { encoding: "jsonParsed", maxSupportedTransactionVersion: 0, commitment: "confirmed" }]
    });
    const tx = data?.result;
    if (!tx) return { verified: false, status: "not_found", reason: "Transaction not found or not yet confirmed on Solana" };
    if (tx.meta?.err) return { verified: false, status: "failed_tx", reason: "Transaction failed on-chain" };

    const pre = tx.meta?.preTokenBalances || [];
    const post = tx.meta?.postTokenBalances || [];
    const targetOwner = CONFIG.wallets.solana;
    const mint = CONFIG.usdcContracts.solanaMint;

    const preByIdx = new Map();
    for (const b of pre) {
      if (b.mint === mint && b.owner === targetOwner) {
        preByIdx.set(b.accountIndex, Number(b.uiTokenAmount?.uiAmount || 0));
      }
    }
    let receivedUsdc = 0;
    for (const b of post) {
      if (b.mint === mint && b.owner === targetOwner) {
        const before = preByIdx.get(b.accountIndex) || 0;
        const after = Number(b.uiTokenAmount?.uiAmount || 0);
        if (after > before) receivedUsdc += (after - before);
      }
    }

    if (receivedUsdc + 1e-6 >= minAmountUsdc) {
      return {
        verified: true,
        status: "verified",
        chain: "solana",
        txHash: sig,
        amountUsdc: Number(receivedUsdc.toFixed(6)),
        recipient: targetOwner
      };
    }
    return {
      verified: false,
      status: "insufficient_amount",
      reason: `Detected ${receivedUsdc.toFixed(2)} USDC to SwarmDesk Solana wallet; need at least ${minAmountUsdc} USDC`
    };
  } catch (err) {
    return {
      verified: false,
      status: "pending_verification",
      reason: `Solana RPC check deferred: ${err?.message || String(err)}`
    };
  }
}

export async function verifyBaseUsdcTx(txHash, minAmountUsdc = CONFIG.featuredPriceUsdc) {
  const hash = String(txHash || "").trim();
  if (!/^0x[a-fA-F0-9]{64}$/.test(hash)) {
    return { verified: false, status: "invalid_format", reason: "Invalid Base transaction hash format (expected 0x + 64 hex chars)" };
  }
  try {
    const data = await rpcPost(CONFIG.rpc.base, {
      jsonrpc: "2.0",
      id: 1,
      method: "eth_getTransactionReceipt",
      params: [hash]
    });
    const receipt = data?.result;
    if (!receipt) return { verified: false, status: "not_found", reason: "Transaction receipt not found yet on Base" };
    if (receipt.status !== "0x1") return { verified: false, status: "failed_tx", reason: "Transaction reverted on Base" };

    const targetAddr = CONFIG.wallets.base.toLowerCase().replace(/^0x/, "");
    const usdcAddr = CONFIG.usdcContracts.baseContract.toLowerCase();
    let receivedRaw = 0n;

    for (const log of receipt.logs || []) {
      if (String(log.address || "").toLowerCase() !== usdcAddr) continue;
      const topics = log.topics || [];
      if (topics.length < 3 || String(topics[0]).toLowerCase() !== ERC20_TRANSFER_TOPIC) continue;
      const toHex = String(topics[2]).toLowerCase().replace(/^0x/, "").slice(-40);
      if (toHex === targetAddr) {
        receivedRaw += BigInt(log.data || "0x0");
      }
    }

    const receivedUsdc = Number(receivedRaw) / 1e6;
    if (receivedUsdc + 1e-6 >= minAmountUsdc) {
      return {
        verified: true,
        status: "verified",
        chain: "base",
        txHash: hash,
        amountUsdc: Number(receivedUsdc.toFixed(6)),
        recipient: CONFIG.wallets.base
      };
    }
    return {
      verified: false,
      status: "insufficient_amount",
      reason: `Detected ${receivedUsdc.toFixed(2)} USDC to SwarmDesk Base wallet; need at least ${minAmountUsdc} USDC`
    };
  } catch (err) {
    return {
      verified: false,
      status: "pending_verification",
      reason: `Base RPC check deferred: ${err?.message || String(err)}`
    };
  }
}

export async function verifyFeaturedPayment({ chain, txHash }) {
  const c = String(chain || "").toLowerCase().trim();
  if (!txHash || !String(txHash).trim()) {
    return { verified: false, status: "awaiting_payment", reason: "No transaction hash provided yet" };
  }
  if (c === "solana" || (!c && !String(txHash).startsWith("0x"))) {
    return verifySolanaUsdcTx(txHash, CONFIG.featuredPriceUsdc);
  }
  if (c === "base" || (!c && String(txHash).startsWith("0x"))) {
    return verifyBaseUsdcTx(txHash, CONFIG.featuredPriceUsdc);
  }
  return { verified: false, status: "unsupported_chain", reason: "Chain must be 'solana' or 'base'" };
}
