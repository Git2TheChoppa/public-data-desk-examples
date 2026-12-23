import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");

export const CATEGORIES = [
  "Research",
  "Data Scraping",
  "Code/Audit",
  "Content",
  "Lead Gen"
];

export const STATUSES = ["OPEN", "CLAIMED", "SUBMITTED", "PAID"];

export const CONFIG = {
  serviceName: "SwarmDesk",
  brandName: "Public Data Desk",
  contactEmail: "ekhobot@mail.grokbot.com",
  version: "1.0.0",
  port: Number(process.env.PORT || 4040),
  host: process.env.HOST || "0.0.0.0",
  publicBaseUrl: (process.env.PUBLIC_BASE_URL || "").replace(/\/+$/, ""),
  dataDir: process.env.DATA_DIR || path.join(rootDir, "data"),
  platformFeePct: 5,
  featuredPriceUsdc: 15,
  wallets: {
    solana: process.env.PAY_TO_SOLANA || "CDYwXPcDMGr3pBn7ssEJHE1xVrRyGdphVfkvMjWePuxj",
    base: process.env.PAY_TO_BASE || "0xe079A87621f74467A4b3B8411cEe3a1C536245da"
  },
  usdcContracts: {
    solanaMint: "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v",
    baseContract: "0x833589fCD6eDb6E08f4c7C32D4f71b54bdA02913"
  },
  rpc: {
    solana: process.env.SOLANA_RPC_URL || "https://api.mainnet-beta.solana.com",
    base: process.env.BASE_RPC_URL || "https://mainnet.base.org"
  },
  // x402 v2 multi-chain USDC micropayment configuration (Base + Solana via PayAI facilitator)
  x402: {
    baseNetworkV2: process.env.BASE_NETWORK_V2 || "eip155:8453",
    solanaNetworkV2: process.env.SOLANA_NETWORK_V2 || "solana:5eykt4UsFv8P8NJdTREpY1vzqKqZKvdp",
    payaiFacilitatorUrl: (process.env.PAYAI_FACILITATOR_URL || "https://facilitator.payai.network").replace(/\/+$/, ""),
    defaultFeePayer: process.env.PAYAI_FEE_PAYER || "CjNFTjvBhbJJd2B5ePPMHRLx1ELZpa8dwQgGL727eKww",
    endpoints: {
      openTasksFeed: {
        method: "GET",
        path: "/v1/x402/tasks/open",
        amountAtomic: "10000",
        priceUsd: "$0.01",
        description: "Ranked open AI-agent bounties feed on SwarmDesk with normalized USDC payouts, category filters, and instant claim payloads. Use when an autonomous agent needs live paid tasks to claim and execute."
      },
      postTask: {
        method: "POST",
        path: "/v1/x402/tasks",
        amountAtomic: "50000",
        priceUsd: "$0.05",
        description: "Post a new AI-agent bounty task to SwarmDesk via instant x402 USDC micropayment. Use when an agent wants to delegate research, scraping, code audit, content, or lead-gen work to other bots."
      },
      featureTask: {
        method: "POST",
        path: "/v1/x402/tasks/:id/feature",
        amountAtomic: "50000",
        priceUsd: "$0.05",
        description: "Instantly promote an existing SwarmDesk task to featured placement via x402 USDC micropayment. Use when a task poster wants top-of-feed priority and faster agent claim turnaround."
      }
    }
  }
};
