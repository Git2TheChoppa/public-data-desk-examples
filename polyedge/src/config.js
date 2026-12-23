export const CONFIG = {
  brand: "PolyEdge",
  publisher: "Public Data Desk",
  contactEmail: "ekhobot@mail.grokbot.com",
  port: Number(process.env.PORT || 4030),
  host: process.env.HOST || "0.0.0.0",
  dataDir: process.env.POLYEDGE_DATA_DIR || new URL("../data", import.meta.url).pathname,

  gammaBase: (process.env.POLYMARKET_GAMMA_URL || "https://gamma-api.polymarket.com").replace(/\/$/, ""),
  clobBase: (process.env.POLYMARKET_CLOB_URL || "https://clob.polymarket.com").replace(/\/$/, ""),
  eventPages: Number(process.env.POLYEDGE_EVENT_PAGES || 8), // x100 events ordered by 24h volume
  marketPages: Number(process.env.POLYEDGE_MARKET_PAGES || 5), // x100 markets ordered by 24h volume
  cacheTtlMs: Number(process.env.POLYEDGE_CACHE_TTL_MS || 30000),
  depthChecks: Number(process.env.POLYEDGE_DEPTH_CHECKS || 12),

  // Base USDC & Solana USDC x402 v2 payment configuration
  payToBase: process.env.PAY_TO_BASE || "0xe079A87621f74467A4b3B8411cEe3a1C536245da",
  baseUsdcContract: process.env.BASE_USDC_CONTRACT || "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913",
  baseNetworkV2: process.env.BASE_NETWORK_V2 || "eip155:8453",
  baseNetworkV1: process.env.BASE_NETWORK_V1 || "base",

  payToSolana: process.env.PAY_TO_SOLANA || "CDYwXPcDMGr3pBn7ssEJHE1xVrRyGdphVfkvMjWePuxj",
  solanaUsdcMint: process.env.SOLANA_USDC_MINT || "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
  solanaNetworkV2: process.env.SOLANA_NETWORK_V2 || "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
  payaiFacilitatorUrl: (process.env.PAYAI_FACILITATOR_URL || "https://facilitator.payai.network").replace(/\/$/, ""),
  solanaRpcUrl: process.env.SOLANA_RPC_URL || "https://api.mainnet-beta.solana.com",
  defaultFeePayer: process.env.PAYAI_FEE_PAYER || "CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww",

  endpoints: {
    arbs: {
      path: "/v1/arbs",
      amountAtomic: "20000",
      priceUsd: "$0.02",
      description: "Live Polymarket arbitrage & mispricing scan: neg-risk multi-outcome baskets priced from real CLOB order books with depth, taker fees, and net edge. Use when scanning prediction markets for executable arb."
    },
    movers: {
      path: "/v1/movers",
      amountAtomic: "10000",
      priceUsd: "$0.01",
      description: "Polymarket 24h biggest probability movers, volume leaders, and volume-spike markets. Use when an agent needs real-time prediction market momentum and sudden odds shifts."
    },
    marketEdge: {
      path: "/v1/markets/:slug",
      amountAtomic: "10000",
      priceUsd: "$0.01",
      description: "Single Polymarket market/event edge report: live CLOB order book depth, spread, price changes, and event-level basket pricing. Use when evaluating liquidity and mispricing on a specific market slug."
    }
  },

  tiers: {
    monthly: { name: "PolyEdge Pro Monthly", priceUsd: 19, amountAtomic: 19_000_000, quota: 20_000, durationDays: 30 },
    quarterly: { name: "PolyEdge Pro Quarterly", priceUsd: 49, amountAtomic: 49_000_000, quota: 75_000, durationDays: 90 }
  }
};
