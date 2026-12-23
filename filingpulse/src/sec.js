import { CONFIG } from "./config.js";

const TX_CODE_LABELS = {
  P: "Open Market Purchase",
  S: "Open Market Sale",
  M: "Option/Derivative Exercise",
  A: "Grant/Award",
  F: "Tax Withholding",
  G: "Gift",
  D: "Disposition to Issuer",
  J: "Other Acquisition/Disposition",
  C: "Conversion of Derivative",
  V: "Voluntary Early Report"
};

const EIGHT_K_ITEMS = {
  "1.01": "Entry into Material Definitive Agreement",
  "1.02": "Termination of Material Definitive Agreement",
  "1.03": "Bankruptcy or Receivership",
  "1.05": "Material Cybersecurity Incidents",
  "2.01": "Completion of Acquisition or Disposition of Assets",
  "2.02": "Results of Operations and Financial Condition (Earnings)",
  "2.03": "Creation of Direct Financial Obligation",
  "2.05": "Costs Associated with Exit or Disposal Activities",
  "2.06": "Material Impairments",
  "3.01": "Notice of Delisting or Failure to Satisfy Listing Rule",
  "3.02": "Unregistered Sales of Equity Securities",
  "4.01": "Changes in Registrant's Certifying Accountant",
  "4.02": "Non-Reliance on Previously Issued Financial Statements",
  "5.01": "Changes in Control of Registrant",
  "5.02": "Departure/Appointment of Directors or Principal Officers",
  "5.03": "Amendments to Articles/Bylaws",
  "5.07": "Submission of Matters to a Vote of Security Holders",
  "7.01": "Regulation FD Disclosure",
  "8.01": "Other Events",
  "9.01": "Financial Statements and Exhibits"
};

// Simple TTL cache
const cache = new Map();
function getCached(key) {
  const entry = cache.get(key);
  if (!entry) return null;
  if (Date.now() > entry.expiresAt) {
    cache.delete(key);
    return null;
  }
  return entry.value;
}
function setCached(key, value, ttlMs) {
  cache.set(key, { value, expiresAt: Date.now() + ttlMs });
}

// Gentle SEC rate limiter (max ~7 req/sec to stay safely below SEC's 10 req/sec limit)
let lastReqAt = 0;
async function secFetch(url, { timeoutMs = 12000 } = {}) {
  const now = Date.now();
  const wait = Math.max(0, 145 - (now - lastReqAt));
  if (wait > 0) await new Promise((r) => setTimeout(r, wait));
  lastReqAt = Date.now();

  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const res = await fetch(url, {
      headers: {
        "User-Agent": CONFIG.secUserAgent,
        "Accept": "application/json, application/xml, text/xml, */*"
      },
      signal: controller.signal
    });
    if (!res.ok) {
      throw new Error(`SEC EDGAR HTTP ${res.status} for ${url}`);
    }
    return await res.text();
  } finally {
    clearTimeout(timer);
  }
}

function decodeXmlEntities(s) {
  return String(s || "")
    .replace(/&amp;/g, "&")
    .replace(/&lt;/g, "<")
    .replace(/&gt;/g, ">")
    .replace(/&quot;/g, '"')
    .replace(/&apos;/g, "'")
    .trim();
}

function extractTag(xml, tagName) {
  const m = xml.match(new RegExp(`<${tagName}[^>]*>([\\s\\S]*?)</${tagName}>`, "i"));
  if (!m) return "";
  return decodeXmlEntities(m[1].replace(/<[^>]+>/g, ""));
}

function extractNestedValue(block, parentTag) {
  const m = block.match(
    new RegExp(`<${parentTag}[^>]*>[\\s\\S]*?<value[^>]*>([\\s\\S]*?)</value>[\\s\\S]*?</${parentTag}>`, "i")
  );
  return m ? decodeXmlEntities(m[1]) : "";
}

function isTruthTag(block, tagName) {
  const v = extractTag(block, tagName).toLowerCase();
  return v === "1" || v === "true";
}

export function parseForm4Xml(xml, meta = {}) {
  const issuerBlock = (xml.match(/<issuer>[\s\S]*?<\/issuer>/i) || [""])[0];
  const issuer = {
    cik: extractTag(issuerBlock, "issuerCik").padStart(10, "0"),
    name: extractTag(issuerBlock, "issuerName"),
    ticker: extractTag(issuerBlock, "issuerTradingSymbol").toUpperCase().replace(/[^A-Z0-9.-]/g, "")
  };

  const ownerBlocks = xml.match(/<reportingOwner>[\s\S]*?<\/reportingOwner>/gi) || [];
  const owners = ownerBlocks.map((ob) => {
    const isDirector = isTruthTag(ob, "isDirector");
    const isOfficer = isTruthTag(ob, "isOfficer");
    const isTenPercentOwner = isTruthTag(ob, "isTenPercentOwner");
    const officerTitle = extractTag(ob, "officerTitle");
    const role = officerTitle || (isOfficer ? "Officer" : isTenPercentOwner ? "10% Owner" : isDirector ? "Director" : "Insider");
    return {
      cik: extractTag(ob, "rptOwnerCik"),
      name: extractTag(ob, "rptOwnerName"),
      isDirector,
      isOfficer,
      isTenPercentOwner,
      officerTitle: officerTitle || null,
      role
    };
  });

  const primaryOwner = owners[0] || {
    cik: "",
    name: "Unknown Insider",
    isDirector: false,
    isOfficer: false,
    isTenPercentOwner: false,
    officerTitle: null,
    role: "Insider"
  };

  const txBlocks = xml.match(/<nonDerivativeTransaction>[\s\S]*?<\/nonDerivativeTransaction>/gi) || [];
  const transactions = txBlocks.map((tb) => {
    const code = extractTag(tb, "transactionCode").toUpperCase();
    const shares = parseFloat(extractNestedValue(tb, "transactionShares")) || 0;
    const price = parseFloat(extractNestedValue(tb, "transactionPricePerShare")) || 0;
    const acquiredDisposed = extractNestedValue(tb, "transactionAcquiredDisposedCode").toUpperCase();
    const sharesAfter = parseFloat(extractNestedValue(tb, "sharesOwnedFollowingTransaction")) || null;
    const ownershipType = extractNestedValue(tb, "directOrIndirectOwnership").toUpperCase() || "D";
    const date = extractNestedValue(tb, "transactionDate");
    const valueUsd = Math.round(shares * price * 100) / 100;
    return {
      date,
      code,
      codeLabel: TX_CODE_LABELS[code] || code || "Unknown",
      acquiredDisposed,
      shares,
      price,
      valueUsd,
      sharesAfter,
      ownershipType
    };
  });

  let openMarketBuyUsd = 0;
  let openMarketSellUsd = 0;
  let openMarketBuyShares = 0;
  let openMarketSellShares = 0;

  for (const tx of transactions) {
    if (tx.code === "P") {
      openMarketBuyUsd += tx.valueUsd;
      openMarketBuyShares += tx.shares;
    } else if (tx.code === "S") {
      openMarketSellUsd += tx.valueUsd;
      openMarketSellShares += tx.shares;
    }
  }

  openMarketBuyUsd = Math.round(openMarketBuyUsd * 100) / 100;
  openMarketSellUsd = Math.round(openMarketSellUsd * 100) / 100;

  return {
    accessionNumber: meta.accessionNumber || null,
    filingDate: meta.filingDate || extractTag(xml, "periodOfReport") || null,
    periodOfReport: extractTag(xml, "periodOfReport") || null,
    filingUrl: meta.filingUrl || null,
    issuer,
    owner: primaryOwner,
    ownerCount: owners.length,
    transactions,
    summary: {
      transactionCount: transactions.length,
      openMarketBuyUsd,
      openMarketSellUsd,
      netOpenMarketUsd: Math.round((openMarketBuyUsd - openMarketSellUsd) * 100) / 100,
      openMarketBuyShares: Math.round(openMarketBuyShares * 100) / 100,
      openMarketSellShares: Math.round(openMarketSellShares * 100) / 100,
      hasOpenMarketBuy: openMarketBuyShares > 0,
      hasOpenMarketSell: openMarketSellShares > 0
    }
  };
}

export function scoreClusterBuy(group) {
  const distinctInsiders = group.insiders.length;
  const insiderScore = Math.min(50, distinctInsiders * 20);

  let roleBonus = 0;
  for (const ins of group.insiders) {
    const title = (ins.role || "").toLowerCase();
    if (/(ceo|chief executive|cfo|chief financial|president|coo)/.test(title)) {
      roleBonus = Math.max(roleBonus, 20);
    } else if (ins.isOfficer) {
      roleBonus = Math.max(roleBonus, 14);
    } else if (ins.isTenPercentOwner) {
      roleBonus = Math.max(roleBonus, 12);
    } else if (ins.isDirector) {
      roleBonus = Math.max(roleBonus, 8);
    }
  }

  const usd = Math.max(1, group.totalBuyUsd);
  const dollarScore = Math.min(30, Math.round(Math.max(0, (Math.log10(usd) - 3) * 8.5)));
  return Math.min(100, insiderScore + roleBonus + dollarScore);
}

export async function loadTickerMap() {
  const cached = getCached("ticker_map");
  if (cached) return cached;

  const raw = await secFetch("https://www.sec.gov/files/company_tickers.json", { timeoutMs: 15000 });
  const parsed = JSON.parse(raw);
  const byTicker = new Map();
  for (const item of Object.values(parsed)) {
    const t = String(item.ticker || "").toUpperCase();
    if (!t) continue;
    byTicker.set(t, {
      ticker: t,
      cik: String(item.cik_str),
      cikPadded: String(item.cik_str).padStart(10, "0"),
      title: String(item.title || "")
    });
  }
  setCached("ticker_map", byTicker, 24 * 60 * 60 * 1000);
  return byTicker;
}

export async function resolveTicker(ticker) {
  const clean = String(ticker || "").trim().toUpperCase();
  if (!clean) return null;
  const map = await loadTickerMap();
  return map.get(clean) || null;
}

function isoDateDaysAgo(days) {
  const d = new Date(Date.now() - days * 86400 * 1000);
  return d.toISOString().slice(0, 10);
}

export async function fetchRecentForm4s({ days = 7, limit = 15, onlyOpenMarketBuys = false } = {}) {
  const safeDays = Math.min(30, Math.max(1, Number(days) || 7));
  const safeLimit = Math.min(40, Math.max(1, Number(limit) || 15));
  const cacheKey = `recent_form4_${safeDays}_${safeLimit}_${onlyOpenMarketBuys}`;
  const cached = getCached(cacheKey);
  if (cached) return cached;

  const startdt = isoDateDaysAgo(safeDays);
  const enddt = isoDateDaysAgo(0);
  const eftsUrl = `https://efts.sec.gov/LATEST/search-index?forms=4&dateRange=custom&startdt=${startdt}&enddt=${enddt}`;
  const raw = await secFetch(eftsUrl, { timeoutMs: 15000 });
  const data = JSON.parse(raw);
  const hits = data?.hits?.hits || [];

  const scanCount = Math.min(hits.length, onlyOpenMarketBuys ? safeLimit * 3 : safeLimit + 5);
  const results = [];

  for (let i = 0; i < scanCount && results.length < safeLimit; i++) {
    const h = hits[i];
    const [adsh, filename] = String(h._id || "").split(":");
    if (!adsh || !filename || !filename.endsWith(".xml")) continue;
    const ciks = h._source?.ciks || [];
    const issuerCik = ciks[ciks.length - 1];
    if (!issuerCik) continue;
    const url = `https://www.sec.gov/Archives/edgar/data/${Number(issuerCik)}/${adsh.replace(/-/g, "")}/${filename}`;
    try {
      const xml = await secFetch(url, { timeoutMs: 10000 });
      const parsed = parseForm4Xml(xml, {
        accessionNumber: adsh,
        filingDate: h._source?.file_date || null,
        filingUrl: url
      });
      if (onlyOpenMarketBuys && !parsed.summary.hasOpenMarketBuy) continue;
      results.push(parsed);
    } catch {
      // Skip malformed/transient XMLs without failing the whole batch
    }
  }

  const out = {
    source: "SEC EDGAR Form 4 (Live XML)",
    window: { startDate: startdt, endDate: enddt, days: safeDays },
    totalFilingsInWindow: data?.hits?.total?.value || hits.length,
    returned: results.length,
    onlyOpenMarketBuys: Boolean(onlyOpenMarketBuys),
    filings: results,
    fetchedAt: new Date().toISOString()
  };
  setCached(cacheKey, out, 5 * 60 * 1000);
  return out;
}

export async function detectClusterBuys({ days = 7, minInsiders = 1, minTotalUsd = 5000, scanLimit = 25 } = {}) {
  const safeDays = Math.min(30, Math.max(1, Number(days) || 7));
  const safeMinInsiders = Math.max(1, Number(minInsiders) || 1);
  const safeMinUsd = Math.max(0, Number(minTotalUsd) || 0);
  const safeScan = Math.min(40, Math.max(5, Number(scanLimit) || 25));

  const recent = await fetchRecentForm4s({ days: safeDays, limit: safeScan, onlyOpenMarketBuys: false });
  const byTicker = new Map();

  for (const f of recent.filings) {
    if (!f.summary.hasOpenMarketBuy || !f.issuer.ticker) continue;
    const t = f.issuer.ticker;
    if (!byTicker.has(t)) {
      byTicker.set(t, {
        ticker: t,
        issuerName: f.issuer.name,
        issuerCik: f.issuer.cik,
        totalBuyUsd: 0,
        totalBuyShares: 0,
        insidersMap: new Map(),
        filings: []
      });
    }
    const g = byTicker.get(t);
    g.totalBuyUsd += f.summary.openMarketBuyUsd;
    g.totalBuyShares += f.summary.openMarketBuyShares;
    const ownerKey = f.owner.cik || f.owner.name;
    if (!g.insidersMap.has(ownerKey)) {
      g.insidersMap.set(ownerKey, {
        name: f.owner.name,
        role: f.owner.role,
        isOfficer: f.owner.isOfficer,
        isDirector: f.owner.isDirector,
        isTenPercentOwner: f.owner.isTenPercentOwner,
        buyUsd: 0,
        buyShares: 0
      });
    }
    const ins = g.insidersMap.get(ownerKey);
    ins.buyUsd = Math.round((ins.buyUsd + f.summary.openMarketBuyUsd) * 100) / 100;
    ins.buyShares = Math.round((ins.buyShares + f.summary.openMarketBuyShares) * 100) / 100;
    g.filings.push({
      accessionNumber: f.accessionNumber,
      filingDate: f.filingDate,
      owner: f.owner.name,
      role: f.owner.role,
      buyUsd: f.summary.openMarketBuyUsd,
      filingUrl: f.filingUrl
    });
  }

  const signals = [];
  for (const g of byTicker.values()) {
    const insiders = Array.from(g.insidersMap.values());
    if (insiders.length < safeMinInsiders) continue;
    if (g.totalBuyUsd < safeMinUsd) continue;
    const signal = {
      ticker: g.ticker,
      issuerName: g.issuerName,
      issuerCik: g.issuerCik,
      distinctInsidersBuying: insiders.length,
      isMultiInsiderCluster: insiders.length >= 2,
      totalBuyUsd: Math.round(g.totalBuyUsd * 100) / 100,
      totalBuyShares: Math.round(g.totalBuyShares * 100) / 100,
      insiders,
      filings: g.filings
    };
    signal.convictionScore = scoreClusterBuy(signal);
    signals.push(signal);
  }

  signals.sort((a, b) => b.convictionScore - a.convictionScore || b.totalBuyUsd - a.totalBuyUsd);

  return {
    source: "FilingPulse Cluster-Buy Signal Engine (SEC EDGAR Form 4)",
    window: recent.window,
    scannedFilings: recent.returned,
    filters: { minInsiders: safeMinInsiders, minTotalUsd: safeMinUsd },
    signalCount: signals.length,
    signals,
    fetchedAt: new Date().toISOString()
  };
}

async function fetchSubmissions(cikPadded) {
  const key = `sub_${cikPadded}`;
  const cached = getCached(key);
  if (cached) return cached;
  const raw = await secFetch(`https://data.sec.gov/submissions/CIK${cikPadded}.json`, { timeoutMs: 15000 });
  const parsed = JSON.parse(raw);
  setCached(key, parsed, 10 * 60 * 1000);
  return parsed;
}

export async function fetchTickerInsiderFlow(ticker, { limit = 10 } = {}) {
  const company = await resolveTicker(ticker);
  if (!company) return null;

  const safeLimit = Math.min(20, Math.max(1, Number(limit) || 10));
  const sub = await fetchSubmissions(company.cikPadded);
  const recent = sub?.filings?.recent || {};
  const forms = recent.form || [];
  const accs = recent.accessionNumber || [];
  const dates = recent.filingDate || [];
  const docs = recent.primaryDocument || [];

  const filings = [];
  let totalBuyUsd = 0;
  let totalSellUsd = 0;
  const buyers = new Set();
  const sellers = new Set();

  for (let i = 0; i < forms.length && filings.length < safeLimit; i++) {
    if (forms[i] !== "4") continue;
    const acc = accs[i];
    const docRaw = String(docs[i] || "");
    const xmlName = docRaw.includes("/") ? docRaw.split("/").pop() : docRaw;
    if (!xmlName || !xmlName.endsWith(".xml")) continue;
    const url = `https://www.sec.gov/Archives/edgar/data/${Number(company.cik)}/${acc.replace(/-/g, "")}/${xmlName}`;
    try {
      const xml = await secFetch(url, { timeoutMs: 10000 });
      const parsed = parseForm4Xml(xml, {
        accessionNumber: acc,
        filingDate: dates[i],
        filingUrl: url
      });
      totalBuyUsd += parsed.summary.openMarketBuyUsd;
      totalSellUsd += parsed.summary.openMarketSellUsd;
      if (parsed.summary.hasOpenMarketBuy) buyers.add(parsed.owner.name);
      if (parsed.summary.hasOpenMarketSell) sellers.add(parsed.owner.name);
      filings.push(parsed);
    } catch {
      // Skip unparseable XML
    }
  }

  totalBuyUsd = Math.round(totalBuyUsd * 100) / 100;
  totalSellUsd = Math.round(totalSellUsd * 100) / 100;
  const netOpenMarketUsd = Math.round((totalBuyUsd - totalSellUsd) * 100) / 100;
  const sentiment =
    totalBuyUsd > 0 && totalSellUsd === 0
      ? "STRONG_ACCUMULATION"
      : netOpenMarketUsd > 0
      ? "NET_BUYING"
      : totalSellUsd > 0 && totalBuyUsd === 0
      ? "NET_DISTRIBUTION"
      : "NEUTRAL";

  return {
    company: {
      ticker: company.ticker,
      name: sub.name || company.title,
      cik: company.cikPadded,
      sic: sub.sic || null,
      sicDescription: sub.sicDescription || null,
      exchanges: sub.exchanges || []
    },
    flowSummary: {
      filingsAnalyzed: filings.length,
      openMarketBuyUsd: totalBuyUsd,
      openMarketSellUsd: totalSellUsd,
      netOpenMarketUsd,
      distinctBuyers: buyers.size,
      distinctSellers: sellers.size,
      sentiment
    },
    filings,
    fetchedAt: new Date().toISOString()
  };
}

export async function fetchTickerMaterialEvents(ticker, { limit = 20 } = {}) {
  const company = await resolveTicker(ticker);
  if (!company) return null;

  const safeLimit = Math.min(40, Math.max(1, Number(limit) || 20));
  const sub = await fetchSubmissions(company.cikPadded);
  const recent = sub?.filings?.recent || {};
  const forms = recent.form || [];
  const accs = recent.accessionNumber || [];
  const dates = recent.filingDate || [];
  const docs = recent.primaryDocument || [];
  const itemsArr = recent.items || [];
  const descArr = recent.primaryDocDescription || [];

  const targetForms = new Set(["8-K", "8-K/A", "SC 13D", "SC 13D/A", "SC 13G", "SC 13G/A", "S-3", "S-3ASR", "424B5"]);
  const events = [];

  for (let i = 0; i < forms.length && events.length < safeLimit; i++) {
    const form = forms[i];
    if (!targetForms.has(form)) continue;
    const acc = accs[i];
    const doc = docs[i] || "";
    const rawItems = Array.isArray(itemsArr[i]) ? itemsArr[i] : [];
    const decodedItems = rawItems.map((code) => ({
      code,
      label: EIGHT_K_ITEMS[code] || `Item ${code}`
    }));
    const category =
      form.startsWith("8-K")
        ? "MATERIAL_EVENT"
        : form.startsWith("SC 13")
        ? "ACTIVIST_OR_LARGE_STAKE"
        : "DILUTION_OR_OFFERING";

    events.push({
      form,
      category,
      filingDate: dates[i],
      accessionNumber: acc,
      description: descArr[i] || form,
      items: decodedItems,
      filingUrl: `https://www.sec.gov/Archives/edgar/data/${Number(company.cik)}/${acc.replace(/-/g, "")}/${doc}`
    });
  }

  return {
    company: {
      ticker: company.ticker,
      name: sub.name || company.title,
      cik: company.cikPadded,
      sicDescription: sub.sicDescription || null
    },
    eventCount: events.length,
    events,
    fetchedAt: new Date().toISOString()
  };
}

export async function fetchCompanyIntelBundle(ticker) {
  const [insiderFlow, materialEvents] = await Promise.all([
    fetchTickerInsiderFlow(ticker, { limit: 8 }),
    fetchTickerMaterialEvents(ticker, { limit: 12 })
  ]);
  if (!insiderFlow) return null;

  return {
    product: "FilingPulse Company Intelligence Bundle",
    company: insiderFlow.company,
    insiderSummary: insiderFlow.flowSummary,
    recentInsiderFilings: insiderFlow.filings.slice(0, 6),
    recentCatalysts: (materialEvents?.events || []).slice(0, 8),
    generatedAt: new Date().toISOString()
  };
}
