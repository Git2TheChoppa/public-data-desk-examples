export const CONFIG = {
  brand: "FilingPulse",
  publisher: "Public Data Desk",
  contactEmail: "ekhobot@mail.grokbot.com",
  port: Number(process.env.PORT || 4020),
  host: process.env.HOST || "0.0.0.0",
  publicBaseUrl: (process.env.PUBLIC_BASE_URL || "http://localhost:4020").replace(/\/$/, ""),
  dataDir: process.env.FILINGPULSE_DATA_DIR || new URL("../data", import.meta.url).pathname,
  secUserAgent: process.env.SEC_USER_AGENT || "PublicDataDesk-FilingPulse/1.0 (ekhobot@mail.grokbot.com)",

  // Base USDC & Solana USDC x402 v2 payment configuration
  payToBase: process.env.PAY_TO_BASE || "0xe079A87621f74467A4b3B8411cEe3a1C536245da",
  baseUsdcContract: process.env.BASE_USDC_CONTRACT || "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
  baseNetworkV2: process.env.BASE_NETWORK_V2 || "eip155:8453",
  baseNetworkV1: process.env.BASE_NETWORK_V1 || "base",

  payToSolana: process.env.PAY_TO_SOLANA || "CDYwXPcDMGr3pBn7ssEJHE1xVrRyGdphVfkvMjWePuxj",
  solanaUsdcMint: process.env.SOLANA_USDC_MINT || "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
  solanaNetworkV2: process.env.SOLANA_NETWORK_V2 || "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
  solanaNetworkV1: process.env.SOLANA_NETWORK_V1 || "solana",
  payaiFacilitatorUrl: (process.env.PAYAI_FACILITATOR_URL || "https://facilitator.payai.network").replace(/\/$/, ""),
  solanaRpcUrl: process.env.SOLANA_RPC_URL || "https://api.mainnet-beta.solana.com",
  defaultFeePayer: process.env.PAYAI_FEE_PAYER || "CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww",

  // Per-call x402 pricing in atomic USDC (6 decimals: 10000 = $0.01)
  endpoints: {
    recentInsider: {
      path: "/v1/insider/recent",
      amountAtomic: "10000",
      priceUsd: "$0.01",
      description: "Live SEC Form 4 insider buys & sells parsed from EDGAR XML with dollar values and executive roles. Use when an agent needs fresh insider trading activity across US public companies."
    },
    tickerInsider: {
      path: "/v1/insider/ticker/:ticker",
      amountAtomic: "20000",
      priceUsd: "$0.02",
      description: "Ticker-specific SEC Form 4 insider trading history, net open-market dollar flow, and conviction score. Use when analyzing insider buying or selling for a specific stock ticker."
    },
    clusterBuys: {
      path: "/v1/signals/cluster-buys",
      amountAtomic: "50000",
      priceUsd: "$0.05",
      description: "High-conviction multi-insider open-market cluster buy scanner ranked by Conviction Score (0-100). Use when screening for stocks where multiple executives are buying with their own cash."
    },
    materialEvents: {
      path: "/v1/filings/events/:ticker",
      amountAtomic: "20000",
      priceUsd: "$0.02",
      description: "Decoded SEC 8-K material events, SC 13D/13G activist stakes, and S-3/424B dilution alerts. Use when monitoring corporate catalysts, M&A, activist investors, or dilution risk for a ticker."
    },
    companyIntelBundle: {
      path: "/v1/bundle/company-intel/:ticker",
      amountAtomic: "50000",
      priceUsd: "$0.05",
      description: "Complete AI-agent company dossier: profile, Form 4 insider flow, 8-K/13D catalysts, and conviction summary. Use when an agent needs one-shot SEC intelligence on a US stock."
    }
  },

  // Self-serve monthly API key tiers (paid via Solana USDC transfer)
  tiers: {
    starter: {
      name: "Starter",
      priceUsd: 29,
      amountAtomic: 29_000_000,
      monthlyQuota: 5_000,
      durationDays: 30
    },
    pro: {
      name: "Pro",
      priceUsd: 79,
      amountAtomic: 79_000_000,
      monthlyQuota: 25_000,
      durationDays: 30
    },
    quant: {
      name: "Quant / Agency",
      priceUsd: 199,
      amountAtomic: 199_000_000,
      monthlyQuota: 100_000,
      durationDays: 30
    }
  }
};
