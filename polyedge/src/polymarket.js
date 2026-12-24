/**
 * Live Polymarket data + scanner. Every number comes from Polymarket's public Gamma / CLOB APIs.
 * Nothing is simulated.
 */
import { CONFIG } from "./config.js";

const UA = "PolyEdge/1.0 (+Public Data Desk)";

async function getJson(url, opts = {}) {
  const res = await fetch(url, {
    ...opts,
    headers: { Accept: "application/json", "Accept-Encoding": "gzip", "User-Agent": UA, ...(opts.headers || {}) },
    signal: AbortSignal.timeout(opts.timeoutMs || 20000)
  });
  if (!res.ok) throw new Error(`Polymarket HTTP ${res.status} for ${url}`);
  return res.json();
}

function parseArr(v) {
  if (Array.isArray(v)) return v;
  if (typeof v !== "string") return [];
  try { const x = JSON.parse(v); return Array.isArray(x) ? x : []; } catch { return []; }
}
const num = (v) => (v === null || v === undefined || v === "" ? null : Number(v));
const r4 = (x) => (x === null || x === undefined || !Number.isFinite(x) ? null : Math.round(x * 10000) / 10000);
const r2 = (x) => (x === null || x === undefined || !Number.isFinite(x) ? null : Math.round(x * 100) / 100);

export function eventUrl(eventSlug) {
  return eventSlug ? `https://polymarket.com/event/${eventSlug}` : null;
}

function isOpen(m) {
  return m && m.active === true && m.closed !== true && m.enableOrderBook !== false;
}

function yesPrice(m) {
  const p = parseArr(m.outcomePrices).map(Number);
  return Number.isFinite(p[0]) ? p[0] : null;
}

function takerFeeRate(m) {
  if (!m.feesEnabled) return 0;
  const rate = Number(m.feeSchedule?.rate);
  return Number.isFinite(rate) ? rate : 0;
}
// Polymarket taker fee per share = feeRate * p * (1 - p)  (docs.polymarket.com/trading/fees)
const feePerShare = (rate, p) => rate * p * (1 - p);

// Memory: Gamma /events pages embed every nested market with long descriptions (~13 MB JSON per
// 100 events, ~24k nested markets across 8 pages). We fetch pages one at a time and immediately
// project each object down to the handful of fields the scanners actually read, so the raw page
// can be garbage-collected before the next one is downloaded.
const slimMarket = (m) => ({
  active: m.active,
  closed: m.closed,
  enableOrderBook: m.enableOrderBook,
  negRiskOther: m.negRiskOther,
  groupItemTitle: m.groupItemTitle,
  question: m.question,
  slug: m.slug,
  clobTokenIds: m.clobTokenIds,
  outcomes: m.outcomes,
  outcomePrices: m.outcomePrices,
  bestBid: m.bestBid,
  bestAsk: m.bestAsk,
  spread: m.spread,
  oneDayPriceChange: m.oneDayPriceChange,
  oneWeekPriceChange: m.oneWeekPriceChange,
  volume24hr: m.volume24hr,
  volume1wk: m.volume1wk,
  volumeNum: m.volumeNum,
  volume: m.volume,
  liquidityNum: m.liquidityNum,
  liquidity: m.liquidity,
  endDate: m.endDate,
  feesEnabled: m.feesEnabled,
  feeSchedule: m.feeSchedule ? { rate: m.feeSchedule.rate } : undefined,
  events: m.events?.[0]?.slug ? [{ slug: m.events[0].slug }] : undefined
});

const slimEvent = (e) => ({
  negRisk: e.negRisk,
  negRiskAugmented: e.negRiskAugmented,
  title: e.title,
  slug: e.slug,
  volume24hr: e.volume24hr,
  volume: e.volume,
  liquidity: e.liquidity,
  endDate: e.endDate,
  markets: Array.isArray(e.markets) ? e.markets.map(slimMarket) : []
});

async function fetchPagesSequential(kind, pages, project, extraQuery = "") {
  const out = [];
  const errors = [];
  for (let i = 0; i < pages; i++) {
    try {
      const p = await getJson(`${CONFIG.gammaBase}/${kind}?active=true&closed=false&limit=100&offset=${i * 100}&order=volume24hr&ascending=false${extraQuery}`);
      if (Array.isArray(p)) {
        for (const x of p) out.push(project(x));
        if (p.length < 100) break; // last page
      } else errors.push("bad page");
    } catch (e) {
      errors.push(e.message);
    }
  }
  return { out, errors };
}

async function fetchEvents() {
  // Memory: by default Gamma embeds every nested market in /events (~43 MB of JSON for the top
  // 100 events, ~24k nested markets). include_markets=false drops them (~0.5 MB per 100 events).
  // Nested markets are only needed for neg-risk basket analysis and the volume-leader market
  // counts, so they are loaded per event afterwards, one event at a time.
  const { out, errors } = await fetchPagesSequential("events", CONFIG.eventPages, slimEvent, "&include_markets=false");
  const need = out.filter((e, i) => e.negRisk || i < 25);
  for (const e of need) {
    try {
      const full = await getJson(`${CONFIG.gammaBase}/events?slug=${encodeURIComponent(e.slug)}`);
      if (Array.isArray(full) && full[0]) {
        e.markets = Array.isArray(full[0].markets) ? full[0].markets.map(slimMarket) : [];
        if (full[0].negRiskAugmented !== undefined) e.negRiskAugmented = full[0].negRiskAugmented;
      }
    } catch (err) {
      errors.push(err.message);
    }
  }
  return { events: out, errors };
}

async function fetchTopMarkets() {
  const { out, errors } = await fetchPagesSequential("markets", CONFIG.marketPages, slimMarket);
  return { markets: out, errors };
}

async function fetchBooks(tokenIds) {
  if (!tokenIds.length) return new Map();
  const map = new Map();
  for (let i = 0; i < tokenIds.length; i += 100) {
    const chunk = tokenIds.slice(i, i + 100);
    try {
      const books = await getJson(`${CONFIG.clobBase}/books`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(chunk.map((token_id) => ({ token_id })))
      });
      for (const b of books || []) {
        const bids = (b.bids || []).map((x) => ({ price: Number(x.price), size: Number(x.size) })).sort((a, c) => c.price - a.price);
        const asks = (b.asks || []).map((x) => ({ price: Number(x.price), size: Number(x.size) })).sort((a, c) => a.price - c.price);
        map.set(String(b.asset_id), { bids, asks, tickSize: b.tick_size, minOrderSize: b.min_order_size });
      }
    } catch {
      // depth stays unknown for this chunk
    }
  }
  return map;
}

function marketSummary(m, eventSlugHint = null) {
  const evSlug = m.events?.[0]?.slug || eventSlugHint;
  const outcomes = parseArr(m.outcomes);
  const prices = parseArr(m.outcomePrices).map(Number);
  return {
    question: m.question,
    slug: m.slug,
    eventSlug: evSlug || null,
    url: eventUrl(evSlug || m.slug),
    outcome: outcomes[0] || "Yes",
    price: r4(prices[0]),
    bestBid: r4(num(m.bestBid)),
    bestAsk: r4(num(m.bestAsk)),
    spread: r4(num(m.spread)),
    change24h: r4(num(m.oneDayPriceChange)),
    change1w: r4(num(m.oneWeekPriceChange)),
    volume24hUsd: r2(num(m.volume24hr) ?? 0),
    volumeTotalUsd: r2(num(m.volumeNum) ?? num(m.volume) ?? 0),
    liquidityUsd: r2(num(m.liquidityNum) ?? num(m.liquidity) ?? 0),
    endDate: m.endDate || null
  };
}

/** Multi-outcome (neg-risk) event: exactly one listed outcome resolves YES when the set is exhaustive. */
function analyzeNegRiskEvent(e) {
  const open = (e.markets || []).filter(isOpen);
  if (open.length < 2) return null;
  const others = (e.markets || []).filter((m) => m.negRiskOther);
  const otherOpen = others.some(isOpen);
  // Augmented neg-risk events can route probability to an "Other"/unlisted bucket; if that bucket
  // is not an open market, buying every listed YES is NOT risk-free.
  const exhaustive = !e.negRiskAugmented || otherOpen;
  const legs = open.map((m) => {
    const toks = parseArr(m.clobTokenIds);
    return {
      outcome: m.groupItemTitle || m.question,
      slug: m.slug,
      yesTokenId: toks[0] ? String(toks[0]) : null,
      mid: yesPrice(m),
      bid: num(m.bestBid),
      ask: num(m.bestAsk),
      feeRate: takerFeeRate(m)
    };
  });
  const sumMid = legs.reduce((a, l) => a + (l.mid ?? 0), 0);
  const missingAsk = legs.filter((l) => l.ask === null).length;
  const missingBid = legs.filter((l) => l.bid === null).length;
  // No ask => cannot buy that leg => treat cost as 1 (no edge). No bid => that leg sells for 0.
  const sumAsk = legs.reduce((a, l) => a + (l.ask ?? 1), 0);
  const sumBid = legs.reduce((a, l) => a + (l.bid ?? 0), 0);
  const buyFees = legs.reduce((a, l) => a + (l.ask !== null ? feePerShare(l.feeRate, l.ask) : 0), 0);
  const sellFees = legs.reduce((a, l) => a + (l.bid !== null ? feePerShare(l.feeRate, l.bid) : 0), 0);
  return {
    type: "multi_outcome",
    title: e.title,
    eventSlug: e.slug,
    url: eventUrl(e.slug),
    outcomes: legs.length,
    exhaustive,
    negRiskAugmented: Boolean(e.negRiskAugmented),
    volume24hUsd: r2(num(e.volume24hr) ?? 0),
    liquidityUsd: r2(num(e.liquidity) ?? 0),
    sumYesMid: r4(sumMid),
    sumYesAsk: r4(sumAsk),
    sumYesBid: r4(sumBid),
    legsMissingAsk: missingAsk,
    legsMissingBid: missingBid,
    avgLegSpread: r4(legs.reduce((acc, l) => acc + ((l.ask ?? 1) - (l.bid ?? 0)), 0) / legs.length),
    buyAllYes: {
      grossEdgePerSet: r4(1 - sumAsk),
      takerFeesPerSet: r4(buyFees),
      netEdgePerSet: r4(1 - sumAsk - buyFees)
    },
    sellAllYes: {
      grossEdgePerSet: r4(sumBid - 1),
      takerFeesPerSet: r4(sellFees),
      netEdgePerSet: r4(sumBid - 1 - sellFees)
    },
    _legs: legs
  };
}

function classify(a) {
  const buyNet = a.buyAllYes.netEdgePerSet;
  const sellNet = a.sellAllYes.netEdgePerSet;
  if (a.exhaustive && buyNet > 0.002) return { kind: "buy_all_yes_arb", direction: "buy", net: buyNet };
  if (a.exhaustive && sellNet > 0.002) return { kind: "sell_all_yes_arb", direction: "sell", net: sellNet };
  if (a.exhaustive && (a.buyAllYes.grossEdgePerSet > 0.002 || a.sellAllYes.grossEdgePerSet > 0.002))
    return { kind: "gross_arb_eaten_by_fees", direction: a.buyAllYes.grossEdgePerSet >= a.sellAllYes.grossEdgePerSet ? "buy" : "sell", net: Math.max(buyNet, sellNet) };
  if (!a.exhaustive && a.sumYesAsk < 1) return { kind: "incomplete_set_discount", direction: "buy", net: buyNet };
  if (a.sumYesMid < 0.985 || a.sumYesMid > 1.015) {
    const envelopeContainsOne = a.sumYesBid <= 1.0 && a.sumYesAsk >= 1.0;
    if (a.legsMissingBid > 0 || a.legsMissingAsk > 0 || a.avgLegSpread > 0.06 || envelopeContainsOne)
      return { kind: "illiquid_mid_distortion", direction: a.sumYesMid < 1 ? "buy" : "sell", net: Math.max(buyNet, sellNet) };
    return { kind: "mid_sum_deviation", direction: a.sumYesMid < 1 ? "buy" : "sell", net: Math.max(buyNet, sellNet) };
  }
  return null;
}

const KIND_RANK = { buy_all_yes_arb: 0, sell_all_yes_arb: 0, gross_arb_eaten_by_fees: 1, mid_sum_deviation: 2, incomplete_set_discount: 3, illiquid_mid_distortion: 4 };

function publicArb(a) {
  const { _legs, ...rest } = a;
  return rest;
}

async function enrichDepth(cands) {
  const toks = [];
  for (const c of cands) for (const l of c._legs) if (l.yesTokenId) toks.push(l.yesTokenId);
  const books = await fetchBooks([...new Set(toks)]);
  for (const c of cands) {
    let minAskSize = Infinity, minBidSize = Infinity, askUsd = 0;
    let okAsk = true, okBid = true;
    const legsOut = [];
    for (const l of c._legs) {
      const b = l.yesTokenId ? books.get(l.yesTokenId) : null;
      const bestAsk = b?.asks?.[0] || null;
      const bestBid = b?.bids?.[0] || null;
      if (!bestAsk) okAsk = false; else minAskSize = Math.min(minAskSize, bestAsk.size);
      if (!bestBid) okBid = false; else minBidSize = Math.min(minBidSize, bestBid.size);
      if (bestAsk) askUsd += bestAsk.price;
      legsOut.push({
        outcome: l.outcome,
        mid: r4(l.mid),
        bestBid: r4(bestBid ? bestBid.price : l.bid),
        bidSize: bestBid ? r2(bestBid.size) : null,
        bestAsk: r4(bestAsk ? bestAsk.price : l.ask),
        askSize: bestAsk ? r2(bestAsk.size) : null,
        takerFeeRate: l.feeRate
      });
    }
    c.legs = legsOut;
    c.clobDepthChecked = books.size > 0;
    c.buyAllYes.maxSetsAtBestAsk = okAsk && Number.isFinite(minAskSize) ? r2(minAskSize) : 0;
    c.buyAllYes.maxNetProfitUsdAtBestAsk = okAsk && Number.isFinite(minAskSize) ? r2(Math.max(0, c.buyAllYes.netEdgePerSet) * minAskSize) : 0;
    c.sellAllYes.maxSetsAtBestBid = okBid && Number.isFinite(minBidSize) ? r2(minBidSize) : 0;
    c.sellAllYes.maxNetProfitUsdAtBestBid = okBid && Number.isFinite(minBidSize) ? r2(Math.max(0, c.sellAllYes.netEdgePerSet) * minBidSize) : 0;
  }
}

function wideSpreadScan(markets) {
  return markets
    .filter(isOpen)
    .filter((m) => {
      const bid = num(m.bestBid), ask = num(m.bestAsk);
      return bid !== null && ask !== null && bid >= 0.05 && ask <= 0.95 && (num(m.volume24hr) ?? 0) >= 20000;
    })
    .map((m) => ({ ...marketSummary(m), type: "wide_spread" }))
    .filter((m) => (m.spread ?? 0) >= 0.02)
    .sort((a, b) => b.spread - a.spread || b.volume24hUsd - a.volume24hUsd);
}

function moverScan(markets) {
  return markets
    .filter(isOpen)
    .filter((m) => m.oneDayPriceChange !== null && m.oneDayPriceChange !== undefined && (num(m.volume24hr) ?? 0) >= 5000)
    .map((m) => marketSummary(m))
    .sort((a, b) => Math.abs(b.change24h ?? 0) - Math.abs(a.change24h ?? 0));
}

function volumeSpikeScan(markets) {
  // 24h volume that is a large share of trailing weekly volume => abnormal activity today
  return markets
    .filter(isOpen)
    .filter((m) => (num(m.volume24hr) ?? 0) >= 25000 && (num(m.volume1wk) ?? 0) > 0)
    .map((m) => {
      const v24 = num(m.volume24hr) ?? 0;
      const v1w = num(m.volume1wk) ?? 0;
      return { ...marketSummary(m), volume1wUsd: r2(v1w), share24hOfWeek: r4(v1w > 0 ? v24 / v1w : null) };
    })
    .filter((m) => m.share24hOfWeek !== null && m.share24hOfWeek >= 0.6)
    .sort((a, b) => b.volume24hUsd - a.volume24hUsd);
}

let cache = { at: 0, data: null, inflight: null };

export async function buildSnapshot({ force = false } = {}) {
  if (!force && cache.data && Date.now() - cache.at < CONFIG.cacheTtlMs) return cache.data;
  if (cache.inflight) return cache.inflight;
  cache.inflight = (async () => {
    const t0 = Date.now();
    // Sequential (not parallel) so the two download/parse peaks never overlap.
    const { events, errors: eErr } = await fetchEvents();
    const { markets, errors: mErr } = await fetchTopMarkets();
    if (!events.length && !markets.length) {
      if (cache.data) return { ...cache.data, stale: true };
      throw new Error("Polymarket APIs unavailable: " + [...eErr, ...mErr].join("; "));
    }
    const negRisk = events.filter((e) => e.negRisk);
    const analyzed = negRisk.map(analyzeNegRiskEvent).filter(Boolean);
    const flagged = [];
    for (const a of analyzed) {
      const c = classify(a);
      if (c) flagged.push({ ...a, kind: c.kind, direction: c.direction, bestNetEdgePerSet: r4(c.net) });
    }
    const dev = (o) => Math.abs((o.sumYesMid ?? 1) - 1);
  flagged.sort((x, y) => KIND_RANK[x.kind] - KIND_RANK[y.kind]
    || (KIND_RANK[x.kind] <= 1 ? (y.bestNetEdgePerSet ?? -9) - (x.bestNetEdgePerSet ?? -9) : dev(y) - dev(x))
    || y.volume24hUsd - x.volume24hUsd);

    const wide = wideSpreadScan(markets);
    const movers = moverScan(markets);
    const spikes = volumeSpikeScan(markets);

    const volumeLeaders = events.slice(0, 25).map((e) => ({
      title: e.title,
      eventSlug: e.slug,
      url: eventUrl(e.slug),
      volume24hUsd: r2(num(e.volume24hr) ?? 0),
      volumeTotalUsd: r2(num(e.volume) ?? 0),
      liquidityUsd: r2(num(e.liquidity) ?? 0),
      markets: (e.markets || []).filter(isOpen).length,
      negRisk: Boolean(e.negRisk),
      endDate: e.endDate || null
    }));

    // Depth-check the most relevant flagged baskets plus top wide-spread markets via the CLOB.
    const depthTargets = flagged.slice(0, CONFIG.depthChecks);
    await enrichDepth(depthTargets);
    for (const f of flagged) if (!f.legs) { f.legs = f._legs.map((l) => ({ outcome: l.outcome, mid: r4(l.mid), bestBid: r4(l.bid), bestAsk: r4(l.ask), takerFeeRate: l.feeRate })); f.clobDepthChecked = false; }

    const opportunities = [
      ...flagged.map(publicArb),
      ...wide.map((w) => ({ ...w, kind: "wide_spread" }))
    ];

    const data = {
      source: "Polymarket public Gamma API + CLOB API (live)",
      generatedAt: new Date().toISOString(),
      buildMs: Date.now() - t0,
      partialErrors: [...eErr, ...mErr],
      stats: {
        eventsScanned: events.length,
        marketsScanned: markets.length,
        negRiskEventsAnalyzed: analyzed.length,
        multiOutcomeFlagged: flagged.length,
        executableNetArbs: flagged.filter((f) => f.kind === "buy_all_yes_arb" || f.kind === "sell_all_yes_arb").length,
        wideSpreadMarkets: wide.length,
        moversTracked: movers.length,
        volumeSpikes: spikes.length,
        top24hEventVolumeUsd: volumeLeaders[0]?.volume24hUsd ?? null
      },
      volumeLeaders,
      movers,
      volumeSpikes: spikes,
      wideSpread: wide,
      multiOutcome: flagged.map(publicArb),
      opportunities,
      // Slim slug index for /v1/markets/:slug (no raw Gamma objects are retained).
      _eventSlugs: new Set(events.map((e) => e.slug)),
      _marketSlugs: buildMarketSlugSet(events, markets)
    };
    cache = { at: Date.now(), data, inflight: null };
    return data;
  })();
  try { return await cache.inflight; } finally { cache.inflight = null; }
}

function buildMarketSlugSet(events, markets) {
  const set = new Set();
  for (const m of markets) if (m.slug) set.add(m.slug);
  for (const e of events) for (const m of e.markets || []) if (m.slug) set.add(m.slug);
  return set;
}

export function stripInternal(s) {
  const { _eventSlugs, _marketSlugs, opportunities, ...rest } = s;
  return rest;
}

export function freeDashboard(s) {
  const top = s.opportunities.slice(0, 3).map((o) => ({ ...o, legs: o.legs ? o.legs.slice(0, 12) : undefined }));
  return {
    source: s.source,
    generatedAt: s.generatedAt,
    stale: Boolean(s.stale),
    stats: s.stats,
    volumeLeaders: s.volumeLeaders.slice(0, 10),
    movers: s.movers.slice(0, 10),
    volumeSpikes: s.volumeSpikes.slice(0, 5),
    freeOpportunities: top,
    lockedOpportunities: Math.max(0, s.opportunities.length - 3),
    totalOpportunities: s.opportunities.length,
    pro: {
      unlocks: "Full real-time opportunity list with per-leg order-book depth, net-of-fee edge, REST API and MCP access",
      monthly: { priceUsd: CONFIG.tiers.monthly.priceUsd, days: 30 },
      quarterly: { priceUsd: CONFIG.tiers.quarterly.priceUsd, days: 90 }
    }
  };
}

export function freeSample(s) {
  return { ...freeDashboard(s), note: "Free sample of live Polymarket data. Full list: GET /v1/arbs (PolyEdge Pro key or x402 $0.02/call)." };
}

export function fullArbs(s, { limit = 100, kind = null } = {}) {
  let list = s.opportunities;
  if (kind) list = list.filter((o) => o.kind === kind);
  return {
    source: s.source,
    generatedAt: s.generatedAt,
    stats: s.stats,
    methodology: {
      multiOutcome: "Neg-risk events where exactly one outcome resolves YES. sumYesAsk = cost to buy 1 YES of every open outcome at the best ask; sumYesBid = proceeds from selling 1 YES of every outcome at the best bid. Net edge subtracts Polymarket taker fees (feeRate x p x (1-p) per share). 'exhaustive' is false for augmented neg-risk events whose Other bucket is not an open market: there a sub-$1 basket is NOT risk-free.",
      wideSpread: "Open markets with >= $20k 24h volume, best bid >= 0.05, best ask <= 0.95 and spread >= 0.02.",
      midDistortion: "If any leg has no bid or no ask, the average leg spread exceeds 0.06, or the executable band [sumYesBid, sumYesAsk] still contains 1.00, the displayed mid-price sum deviation cannot be traded; flagged as illiquid_mid_distortion rather than a tradable mispricing.",
      kinds: ["buy_all_yes_arb", "sell_all_yes_arb", "gross_arb_eaten_by_fees", "mid_sum_deviation", "incomplete_set_discount", "illiquid_mid_distortion", "wide_spread"]
    },
    count: list.length,
    opportunities: list.slice(0, Math.max(1, Math.min(500, limit)))
  };
}

export function fullMovers(s, { limit = 50 } = {}) {
  const n = Math.max(1, Math.min(200, limit));
  return {
    source: s.source,
    generatedAt: s.generatedAt,
    biggestMovers24h: s.movers.slice(0, n),
    volumeLeaders: s.volumeLeaders.slice(0, n),
    volumeSpikes: s.volumeSpikes.slice(0, n)
  };
}

export async function marketEdge(s, slug) {
  const clean = String(slug || "").trim().toLowerCase();
  if (!/^[a-z0-9-]{1,200}$/.test(clean)) return null;
  let event = null;
  let market = null;
  if ((s._eventSlugs || new Set()).has(clean)) {
    // Known event slug: fetch the full live event (raw events are not kept in memory).
    const ev = await getJson(`${CONFIG.gammaBase}/events?slug=${encodeURIComponent(clean)}`).catch(() => []);
    if (Array.isArray(ev) && ev[0]) event = ev[0];
  }
  if (!event && (s._marketSlugs || new Set()).has(clean)) {
    // Known market slug: fetch the live market (raw snapshot markets are not kept in memory).
    const mk = await getJson(`${CONFIG.gammaBase}/markets?slug=${encodeURIComponent(clean)}`).catch(() => []);
    if (Array.isArray(mk) && mk[0]) { market = mk[0]; if (mk[0].events?.[0]) event = mk[0].events[0]; }
  }
  if (!event && !market) {
    const [ev, mk] = await Promise.all([
      getJson(`${CONFIG.gammaBase}/events?slug=${encodeURIComponent(clean)}`).catch(() => []),
      getJson(`${CONFIG.gammaBase}/markets?slug=${encodeURIComponent(clean)}`).catch(() => [])
    ]);
    if (Array.isArray(ev) && ev[0]) event = ev[0];
    if (Array.isArray(mk) && mk[0]) { market = mk[0]; if (!event && mk[0].events?.[0]) event = mk[0].events[0]; }
  }
  if (!event && market?.events?.[0]?.slug) {
    const ev = await getJson(`${CONFIG.gammaBase}/events?slug=${encodeURIComponent(market.events[0].slug)}`).catch(() => []);
    if (Array.isArray(ev) && ev[0]) event = ev[0];
  }
  if (!event && !market) return null;

  const out = { source: "Polymarket public Gamma API + CLOB API (live)", generatedAt: new Date().toISOString() };
  if (market) {
    const toks = parseArr(market.clobTokenIds).map(String);
    const books = await fetchBooks(toks.slice(0, 2));
    const outcomes = parseArr(market.outcomes);
    out.market = {
      ...marketSummary(market, event?.slug),
      feesEnabled: Boolean(market.feesEnabled),
      takerFeeRate: takerFeeRate(market),
      orderBooks: toks.slice(0, 2).map((t, i) => {
        const b = books.get(t);
        return {
          outcome: outcomes[i] || null,
          bids: (b?.bids || []).slice(0, 5).map((x) => ({ price: x.price, size: r2(x.size) })),
          asks: (b?.asks || []).slice(0, 5).map((x) => ({ price: x.price, size: r2(x.size) }))
        };
      })
    };
    const yb = books.get(toks[0]);
    if (yb?.asks?.[0] && yb?.bids?.[0]) {
      const bid = yb.bids[0].price, ask = yb.asks[0].price;
      out.market.bookSpread = r4(ask - bid);
      out.market.bookMid = r4((ask + bid) / 2);
    }
  }
  if (event) {
    out.event = {
      title: event.title,
      slug: event.slug,
      url: eventUrl(event.slug),
      negRisk: Boolean(event.negRisk),
      volume24hUsd: r2(num(event.volume24hr) ?? 0),
      liquidityUsd: r2(num(event.liquidity) ?? 0),
      openMarkets: (event.markets || []).filter(isOpen).length
    };
    if (event.negRisk) {
      const a = analyzeNegRiskEvent(event);
      if (a) {
        const c = classify(a);
        await enrichDepth([a]);
        out.eventBasket = { ...publicArb(a), kind: c?.kind || "fair" };
      }
    } else {
      out.eventMarkets = (event.markets || []).filter(isOpen).slice(0, 40).map((m) => marketSummary(m, event.slug));
    }
  }
  return out;
}
