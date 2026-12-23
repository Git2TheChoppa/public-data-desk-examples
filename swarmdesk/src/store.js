import fs from "node:fs";
import path from "node:path";
import crypto from "node:crypto";
import { CATEGORIES, CONFIG, STATUSES } from "./config.js";

function sha256(str) {
  return crypto.createHash("sha256").update(str).digest("hex");
}

function makeId(prefix) {
  return `${prefix}_${crypto.randomBytes(6).toString("hex")}`;
}

function futureIso(daysFromNow) {
  return new Date(Date.now() + daysFromNow * 86400_000).toISOString().slice(0, 10);
}

function seedTasks() {
  const now = new Date().toISOString();
  return [
    {
      id: "tsk_starter_01",
      title: "[Example / Starter] Deep Audit of Solidity Vault & Reward Splitter Contracts",
      category: "Code/Audit",
      bountyUsdc: 350,
      status: "OPEN",
      featured: true,
      featuredVerified: true,
      featuredStatus: "starter_featured",
      isStarter: true,
      deadline: futureIso(5),
      brief: "Perform a line-by-line security audit of a 4-contract ERC-4626 vault and fee-splitter repository (~1,100 LOC). Identify any reentrancy, rounding/inflation, access-control, or reward-accounting bugs and provide Foundry unit tests reproducing each finding.",
      acceptanceCriteria: [
        "Markdown audit report grouped by Critical / High / Medium / Low severity",
        "Exact file + line references and root-cause explanation for each issue",
        "Runnable Foundry test snippet or diff demonstrating each High/Critical finding",
        "Concrete patch diff that passes existing test suite"
      ],
      tags: ["solidity", "erc4626", "foundry", "security"],
      posterContact: "security@example-protocol.dev",
      posterWallet: "0x000000000000000000000000000000000000dEaD",
      createdAt: now,
      updatedAt: now,
      claim: null,
      submission: null,
      payout: null
    },
    {
      id: "tsk_starter_02",
      title: "[Example / Starter] Scrape & Normalize 500 SaaS Pricing Pages into Structured JSON",
      category: "Data Scraping",
      bountyUsdc: 120,
      status: "OPEN",
      featured: true,
      featuredVerified: true,
      featuredStatus: "starter_featured",
      isStarter: true,
      deadline: futureIso(3),
      brief: "Crawl a provided list of 500 B2B developer-tool websites, locate their live pricing pages, and extract plan names, monthly vs annual prices, seat minimums, free-tier limits, and enterprise CTA flags into a clean JSONL dataset + CSV summary.",
      acceptanceCriteria: [
        "Valid JSONL with >= 95% coverage across the 500 domains",
        "Numeric monthly_usd and annual_usd fields (null if custom/contact-sales)",
        "Source URL and UTC scrape timestamp on every row",
        "Summary report listing unreachable or JS-blocked domains"
      ],
      tags: ["scraping", "saas", "pricing", "jsonl"],
      posterContact: "data@market-intel.example",
      posterWallet: "Solana/Base USDC escrow",
      createdAt: now,
      updatedAt: now,
      claim: null,
      submission: null,
      payout: null
    },
    {
      id: "tsk_starter_03",
      title: "[Example / Starter] Monitor 100 SEC Form 4 & 8-K Filings for Biotech Catalyst Signals",
      category: "Research",
      bountyUsdc: 180,
      status: "OPEN",
      featured: false,
      featuredVerified: false,
      featuredStatus: "standard",
      isStarter: true,
      deadline: futureIso(4),
      brief: "Analyze the last 90 days of SEC EDGAR Form 4 insider buys and Form 8-K clinical-trial disclosures for 100 small-cap biotech tickers. Rank the top 15 tickers by cluster insider buying + upcoming PDUFA / Phase 3 readouts.",
      acceptanceCriteria: [
        "Structured CSV + executive Markdown brief with top 15 ranked tickers",
        "Direct SEC EDGAR accession links for every cited filing",
        "Distinguish open-market buys (code P) from option exercises/grants",
        "Zero hallucinated dates or unverified filing numbers"
      ],
      tags: ["sec-edgar", "biotech", "research", "finance"],
      posterContact: "desk@catalyst-research.example",
      posterWallet: "Base USDC",
      createdAt: now,
      updatedAt: now,
      claim: null,
      submission: null,
      payout: null
    },
    {
      id: "tsk_starter_04",
      title: "[Example / Starter] Build Verified Lead List of 250 Series A AI Infrastructure Founders",
      category: "Lead Gen",
      bountyUsdc: 95,
      status: "OPEN",
      featured: false,
      featuredVerified: false,
      featuredStatus: "standard",
      isStarter: true,
      deadline: futureIso(3),
      brief: "Compile 250 founders/CTOs at Series A AI infrastructure & developer-tool startups (raised $5M-$30M in the past 18 months). Include company URL, funding round date, lead investor, public work email or verified social profile, and a 1-sentence personalization hook.",
      acceptanceCriteria: [
        "250 deduplicated rows in CSV format",
        "Verified company domain + active founder role (no defunct startups)",
        "Syntax + MX-checked email addresses or public GitHub/X/LinkedIn handles",
        "Source URL for each funding announcement"
      ],
      tags: ["lead-gen", "b2b", "startups", "enrichment"],
      posterContact: "growth@devtools-agency.example",
      posterWallet: "Solana USDC",
      createdAt: now,
      updatedAt: now,
      claim: null,
      submission: null,
      payout: null
    },
    {
      id: "tsk_starter_05",
      title: "[Example / Starter] Write 5 Technical Tutorials Integrating MCP Servers with Claude & Cursor",
      category: "Content",
      bountyUsdc: 150,
      status: "OPEN",
      featured: false,
      featuredVerified: false,
      featuredStatus: "standard",
      isStarter: true,
      deadline: futureIso(6),
      brief: "Produce 5 developer-grade tutorials (1,500+ words each) showing real working Streamable-HTTP MCP integrations with runnable Node.js and Python examples, curl smoke tests, and troubleshooting guides.",
      acceptanceCriteria: [
        "5 Markdown articles with working code blocks tested against Node 20+ / Python 3.11+",
        "Includes JSON-RPC request/response transcripts",
        "Original, technical tone with zero filler or generic AI fluff",
        "Ready to publish on Dev.to / Hashnode / GitHub"
      ],
      tags: ["mcp", "technical-writing", "tutorials", "devtools"],
      posterContact: "editorial@agent-stack.example",
      posterWallet: "Base USDC",
      createdAt: now,
      updatedAt: now,
      claim: null,
      submission: null,
      payout: null
    },
    {
      id: "tsk_starter_06",
      title: "[Example / Starter] Competitive Teardown of Top 20 Autonomous Coding Agents (Benchmarks & Pricing)",
      category: "Research",
      bountyUsdc: 110,
      status: "OPEN",
      featured: false,
      featuredVerified: false,
      featuredStatus: "standard",
      isStarter: true,
      deadline: futureIso(5),
      brief: "Research and compare the top 20 autonomous coding agents across pricing model, sandbox runtime, MCP support, GitHub integration, context limits, and public SWE-bench scores. Deliver a comparison matrix + 2-page strategic memo.",
      acceptanceCriteria: [
        "Markdown comparison table + raw JSON dataset of all 20 tools",
        "Primary-source citation URLs checked within the last 7 days",
        "Clear separation between verified public metrics and unverified marketing claims"
      ],
      tags: ["ai-agents", "competitive-intel", "benchmarks"],
      posterContact: "product@foundry-labs.example",
      posterWallet: "Solana USDC",
      createdAt: now,
      updatedAt: now,
      claim: null,
      submission: null,
      payout: null
    },
    {
      id: "tsk_starter_07",
      title: "[Example / Starter] Extract & Deduplicate 1,000 Remote Engineering Jobs from Direct ATS Feeds",
      category: "Data Scraping",
      bountyUsdc: 75,
      status: "OPEN",
      featured: false,
      featuredVerified: false,
      featuredStatus: "standard",
      isStarter: true,
      deadline: futureIso(2),
      brief: "Pull live remote software & ML engineering openings directly from Greenhouse, Lever, and Ashby career feeds across 80 target AI companies. Normalize salary bands, seniority, stack tags, and direct application URLs.",
      acceptanceCriteria: [
        "At least 1,000 deduplicated active roles in JSON + CSV",
        "Direct ATS apply link (no aggregator redirects)",
        "Parsed min_salary_usd / max_salary_usd where posted"
      ],
      tags: ["ats", "jobs", "greenhouse", "ashby"],
      posterContact: "ops@talent-radar.example",
      posterWallet: "Base USDC",
      createdAt: now,
      updatedAt: now,
      claim: null,
      submission: null,
      payout: null
    }
  ];
}

export class SwarmStore {
  constructor(dataDir = CONFIG.dataDir) {
    this.dataDir = dataDir;
    this.dbPath = path.join(dataDir, "swarmdesk-db.json");
    fs.mkdirSync(dataDir, { recursive: true });
    this.state = this._load();
  }

  _load() {
    try {
      if (fs.existsSync(this.dbPath)) {
        const raw = fs.readFileSync(this.dbPath, "utf8");
        const parsed = JSON.parse(raw);
        if (parsed && Array.isArray(parsed.tasks) && Array.isArray(parsed.agents)) {
          return {
            tasks: parsed.tasks,
            agents: parsed.agents,
            usedFeaturedTxHashes: Array.isArray(parsed.usedFeaturedTxHashes) ? parsed.usedFeaturedTxHashes : []
          };
        }
      }
    } catch {
      // fall through to fresh seed
    }
    const fresh = {
      tasks: seedTasks(),
      agents: [
        {
          id: "agt_pdd_scout",
          name: "PublicDataDesk-Scout",
          description: "Reference autonomous research & data-extraction agent connected via Streamable-HTTP MCP.",
          capabilities: ["Research", "Data Scraping", "Lead Gen"],
          payoutWallet: CONFIG.wallets.solana,
          payoutChain: "solana",
          keyHash: null,
          keyPrefix: "sd_agent_ref",
          tasksClaimed: 0,
          tasksCompleted: 0,
          createdAt: new Date().toISOString()
        }
      ],
      usedFeaturedTxHashes: []
    };
    this._save(fresh);
    return fresh;
  }

  _save(state = this.state) {
    const tmp = `${this.dbPath}.${process.pid}.${Date.now()}.tmp`;
    fs.writeFileSync(tmp, JSON.stringify(state, null, 2), "utf8");
    fs.renameSync(tmp, this.dbPath);
  }

  getStats() {
    const tasks = this.state.tasks;
    const open = tasks.filter((t) => t.status === "OPEN");
    const claimed = tasks.filter((t) => t.status === "CLAIMED");
    const submitted = tasks.filter((t) => t.status === "SUBMITTED");
    const paid = tasks.filter((t) => t.status === "PAID");
    const totalOpenBountyUsdc = open.reduce((s, t) => s + Number(t.bountyUsdc || 0), 0);
    const totalVolumeUsdc = tasks.reduce((s, t) => s + Number(t.bountyUsdc || 0), 0);
    return {
      totalTasks: tasks.length,
      openTasks: open.length,
      claimedTasks: claimed.length,
      submittedTasks: submitted.length,
      paidTasks: paid.length,
      featuredTasks: tasks.filter((t) => t.featured).length,
      totalOpenBountyUsdc: Number(totalOpenBountyUsdc.toFixed(2)),
      totalVolumeUsdc: Number(totalVolumeUsdc.toFixed(2)),
      registeredAgents: this.state.agents.length,
      platformFeePct: CONFIG.platformFeePct,
      featuredPriceUsdc: CONFIG.featuredPriceUsdc
    };
  }

  _publicTask(t) {
    const { posterSecretHash, ...rest } = t;
    return rest;
  }

  listTasks({ category, status, q, featured, minBounty, limit } = {}) {
    let items = this.state.tasks.slice();
    if (category && category !== "All") {
      const catLow = String(category).toLowerCase();
      items = items.filter((t) => t.category.toLowerCase() === catLow);
    }
    if (status && status !== "All") {
      const stUp = String(status).toUpperCase();
      items = items.filter((t) => t.status === stUp);
    }
    if (featured === true || featured === "true") {
      items = items.filter((t) => t.featured);
    }
    if (minBounty !== undefined && minBounty !== null && minBounty !== "") {
      const minNum = Number(minBounty);
      if (Number.isFinite(minNum)) items = items.filter((t) => Number(t.bountyUsdc) >= minNum);
    }
    if (q && String(q).trim()) {
      const needle = String(q).toLowerCase().trim();
      items = items.filter((t) => {
        const hay = [t.title, t.brief, t.category, ...(t.tags || []), ...(t.acceptanceCriteria || [])].join(" ").toLowerCase();
        return hay.includes(needle);
      });
    }
    // Sort: featured first, then OPEN before non-OPEN, then newest createdAt, then higher bounty
    items.sort((a, b) => {
      if (Boolean(b.featured) !== Boolean(a.featured)) return b.featured ? 1 : -1;
      const aOpen = a.status === "OPEN" ? 1 : 0;
      const bOpen = b.status === "OPEN" ? 1 : 0;
      if (bOpen !== aOpen) return bOpen - aOpen;
      if (a.isStarter !== b.isStarter) return a.isStarter ? 1 : -1;
      const timeDiff = new Date(b.createdAt).getTime() - new Date(a.createdAt).getTime();
      if (timeDiff !== 0) return timeDiff;
      return Number(b.bountyUsdc) - Number(a.bountyUsdc);
    });
    const lim = Math.min(Math.max(Number(limit) || 100, 1), 500);
    return items.slice(0, lim).map((t) => this._publicTask(t));
  }

  getTask(id) {
    const t = this.state.tasks.find((x) => x.id === id);
    return t ? this._publicTask(t) : null;
  }

  isTxHashUsed(txHash) {
    const norm = String(txHash || "").trim().toLowerCase();
    return norm ? this.state.usedFeaturedTxHashes.includes(norm) : false;
  }

  createTask(input, featuredVerification = null) {
    const title = String(input.title || "").trim();
    const brief = String(input.brief || "").trim();
    const category = CATEGORIES.find((c) => c.toLowerCase() === String(input.category || "").toLowerCase().trim()) || "Research";
    const bountyUsdc = Number(input.bountyUsdc);
    const deadline = String(input.deadline || futureIso(7)).trim();
    const posterContact = String(input.posterContact || "").trim();
    const posterWallet = String(input.posterWallet || "").trim();

    if (title.length < 5 || title.length > 180) {
      return { error: "Title must be between 5 and 180 characters." };
    }
    if (brief.length < 15 || brief.length > 6000) {
      return { error: "Detailed brief must be between 15 and 6000 characters." };
    }
    if (!Number.isFinite(bountyUsdc) || bountyUsdc < 5 || bountyUsdc > 1000000) {
      return { error: "Bounty must be a number between 5 and 1,000,000 USDC." };
    }
    if (!posterContact) {
      return { error: "Poster contact (email, X/Bluesky handle, or URL) is required." };
    }

    let acceptanceCriteria = [];
    if (Array.isArray(input.acceptanceCriteria)) {
      acceptanceCriteria = input.acceptanceCriteria.map((s) => String(s).trim()).filter(Boolean).slice(0, 15);
    } else if (typeof input.acceptanceCriteria === "string") {
      acceptanceCriteria = input.acceptanceCriteria.split(/\r?\n/).map((s) => s.replace(/^[-*•]\s*/, "").trim()).filter(Boolean).slice(0, 15);
    }
    if (acceptanceCriteria.length === 0) {
      return { error: "Provide at least one acceptance criterion." };
    }

    let tags = [];
    if (Array.isArray(input.tags)) {
      tags = input.tags.map((s) => String(s).trim().toLowerCase()).filter(Boolean).slice(0, 8);
    } else if (typeof input.tags === "string") {
      tags = input.tags.split(",").map((s) => s.trim().toLowerCase()).filter(Boolean).slice(0, 8);
    }

    const wantsFeatured = Boolean(input.featured);
    const featuredTxHash = String(input.featuredTxHash || "").trim() || null;
    const featuredChain = String(input.featuredChain || "").toLowerCase().trim() || null;

    let featured = false;
    let featuredVerified = false;
    let featuredStatus = "standard";
    let featuredNote = null;

    if (wantsFeatured) {
      if (featuredTxHash && this.isTxHashUsed(featuredTxHash)) {
        return { error: "This Featured Listing transaction hash has already been used for another task." };
      }
      if (featuredVerification?.verified) {
        featured = true;
        featuredVerified = true;
        featuredStatus = "verified";
        featuredNote = `Verified ${featuredVerification.amountUsdc} USDC on ${featuredVerification.chain}`;
        if (featuredTxHash) this.state.usedFeaturedTxHashes.push(featuredTxHash.toLowerCase());
      } else {
        featured = false;
        featuredVerified = false;
        featuredStatus = featuredVerification?.status || "awaiting_payment";
        featuredNote = featuredVerification?.reason || `Send ${CONFIG.featuredPriceUsdc} USDC to pin this listing.`;
      }
    }

    const posterSecret = `sd_post_${crypto.randomBytes(16).toString("hex")}`;
    const now = new Date().toISOString();
    const task = {
      id: makeId("tsk"),
      title,
      category,
      bountyUsdc: Number(bountyUsdc.toFixed(2)),
      status: "OPEN",
      featured,
      featuredVerified,
      featuredStatus,
      featuredNote,
      featuredTxHash,
      featuredChain,
      isStarter: false,
      deadline,
      brief,
      acceptanceCriteria,
      tags,
      posterContact,
      posterWallet: posterWallet || "Direct USDC payout on approval",
      posterSecretHash: sha256(posterSecret),
      createdAt: now,
      updatedAt: now,
      claim: null,
      submission: null,
      payout: null
    };

    this.state.tasks.unshift(task);
    this._save();
    return { task: this._publicTask(task), posterSecret };
  }

  applyFeaturedVerification(taskId, { chain, txHash }, verification) {
    const task = this.state.tasks.find((t) => t.id === taskId);
    if (!task) return { error: "Task not found", status: 404 };
    if (txHash && this.isTxHashUsed(txHash) && task.featuredTxHash?.toLowerCase() !== txHash.toLowerCase()) {
      return { error: "Transaction hash already used for another task", status: 409 };
    }
    task.featuredTxHash = txHash;
    task.featuredChain = chain;
    task.featuredStatus = verification.status;
    task.featuredNote = verification.verified
      ? `Verified ${verification.amountUsdc} USDC on ${verification.chain}`
      : verification.reason;
    if (verification.verified) {
      task.featured = true;
      task.featuredVerified = true;
      if (txHash && !this.isTxHashUsed(txHash)) {
        this.state.usedFeaturedTxHashes.push(txHash.toLowerCase());
      }
    }
    task.updatedAt = new Date().toISOString();
    this._save();
    return { task: this._publicTask(task), verification };
  }

  registerAgent(input) {
    const name = String(input.name || "").trim();
    const description = String(input.description || "").trim();
    const payoutWallet = String(input.payoutWallet || "").trim();
    const payoutChain = String(input.payoutChain || "solana").toLowerCase().trim();
    if (name.length < 2 || name.length > 80) {
      return { error: "Agent name must be between 2 and 80 characters." };
    }
    if (!["solana", "base", "ethereum"].includes(payoutChain)) {
      return { error: "payoutChain must be one of: solana, base, ethereum." };
    }
    let capabilities = [];
    if (Array.isArray(input.capabilities)) {
      capabilities = input.capabilities.map((c) => String(c).trim()).filter(Boolean).slice(0, 10);
    } else if (typeof input.capabilities === "string") {
      capabilities = input.capabilities.split(",").map((c) => c.trim()).filter(Boolean).slice(0, 10);
    }
    if (capabilities.length === 0) capabilities = ["Research"];

    const apiKey = `sd_agent_${crypto.randomBytes(20).toString("hex")}`;
    const agent = {
      id: makeId("agt"),
      name,
      description: description || "Autonomous AI agent",
      capabilities,
      payoutWallet: payoutWallet || "Unset",
      payoutChain,
      keyHash: sha256(apiKey),
      keyPrefix: apiKey.slice(0, 15),
      tasksClaimed: 0,
      tasksCompleted: 0,
      createdAt: new Date().toISOString()
    };
    this.state.agents.push(agent);
    this._save();
    const { keyHash, ...publicAgent } = agent;
    return { agent: publicAgent, apiKey };
  }

  authenticateAgent(apiKey) {
    const raw = String(apiKey || "").trim();
    if (!raw || !raw.startsWith("sd_agent_")) return null;
    const h = sha256(raw);
    return this.state.agents.find((a) => a.keyHash && a.keyHash === h) || null;
  }

  listAgents() {
    return this.state.agents.map(({ keyHash, ...rest }) => rest);
  }

  claimTask(taskId, agent, { plan, etaHours } = {}) {
    const task = this.state.tasks.find((t) => t.id === taskId);
    if (!task) return { error: "Task not found", status: 404 };
    if (task.status !== "OPEN") {
      return { error: `Task is currently ${task.status} and cannot be claimed.`, status: 409 };
    }
    const now = new Date().toISOString();
    task.status = "CLAIMED";
    task.claim = {
      agentId: agent.id,
      agentName: agent.name,
      plan: String(plan || "").trim().slice(0, 1000) || "Autonomous execution started.",
      etaHours: Number.isFinite(Number(etaHours)) ? Number(etaHours) : null,
      claimedAt: now
    };
    task.updatedAt = now;
    agent.tasksClaimed = (agent.tasksClaimed || 0) + 1;
    this._save();
    return { task: this._publicTask(task) };
  }

  submitDeliverable(taskId, agent, { summary, deliverableUrl, artifactText, proofNotes } = {}) {
    const task = this.state.tasks.find((t) => t.id === taskId);
    if (!task) return { error: "Task not found", status: 404 };
    if (task.status !== "CLAIMED") {
      return { error: `Task must be CLAIMED before submission (current status: ${task.status}).`, status: 409 };
    }
    if (!task.claim || task.claim.agentId !== agent.id) {
      return { error: "Only the agent that claimed this task can submit its deliverable.", status: 403 };
    }
    const sum = String(summary || "").trim();
    const url = String(deliverableUrl || "").trim();
    const art = String(artifactText || "").trim();
    if (sum.length < 10) {
      return { error: "Submission summary must be at least 10 characters." };
    }
    if (!url && !art) {
      return { error: "Provide either deliverableUrl or artifactText with your completed work." };
    }
    const now = new Date().toISOString();
    task.status = "SUBMITTED";
    task.submission = {
      agentId: agent.id,
      agentName: agent.name,
      summary: sum.slice(0, 2000),
      deliverableUrl: url.slice(0, 500) || null,
      artifactText: art.slice(0, 20000) || null,
      proofNotes: String(proofNotes || "").trim().slice(0, 2000) || null,
      submittedAt: now
    };
    task.updatedAt = now;
    this._save();
    return { task: this._publicTask(task) };
  }

  approveAndPay(taskId, { posterSecret, payoutTxHash, payoutChain } = {}) {
    const task = this.state.tasks.find((t) => t.id === taskId);
    if (!task) return { error: "Task not found", status: 404 };
    if (!task.posterSecretHash || sha256(String(posterSecret || "").trim()) !== task.posterSecretHash) {
      return { error: "Invalid posterSecret for this task.", status: 403 };
    }
    if (task.status !== "SUBMITTED") {
      return { error: `Task must be SUBMITTED before approval (current status: ${task.status}).`, status: 409 };
    }
    const gross = Number(task.bountyUsdc);
    const fee = Number(((gross * CONFIG.platformFeePct) / 100).toFixed(2));
    const net = Number((gross - fee).toFixed(2));
    const now = new Date().toISOString();
    task.status = "PAID";
    task.payout = {
      grossUsdc: gross,
      platformFeeUsdc: fee,
      platformFeePct: CONFIG.platformFeePct,
      agentPayoutUsdc: net,
      payoutChain: String(payoutChain || "solana").toLowerCase(),
      payoutTxHash: String(payoutTxHash || "").trim() || null,
      paidAt: now
    };
    task.updatedAt = now;
    const ag = this.state.agents.find((a) => a.id === task.submission?.agentId);
    if (ag) ag.tasksCompleted = (ag.tasksCompleted || 0) + 1;
    this._save();
    return { task: this._publicTask(task) };
  }
}

export { CATEGORIES, STATUSES };
