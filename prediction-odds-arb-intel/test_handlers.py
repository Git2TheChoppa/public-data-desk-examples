"""Direct handler tests against live Polymarket Gamma + Kalshi public APIs (bypasses payment)."""
import asyncio, json, time, resource
import scanner


async def main():
    t0 = time.time()
    a = await scanner.cross_venue_arb()
    json.dumps(a, allow_nan=False)
    print(f"== cross-venue-arb ({time.time()-t0:.2f}s) coverage={a['coverage']} stats={a['stats']} errors={a['upstream_errors']}")
    for x in a["pairs"][:8]:
        print(f"   {x['match_score']} [{x['category']}] P: {x['polymarket']['title'][:60]} ({x['polymarket']['outcome_label']}) {x['polymarket_prob']}"
              f" | K: {x['kalshi']['title'][:55]} ({x['kalshi']['outcome_label']}) {x['kalshi_prob']} | spread {x['spread_bps']}bps edge {x['gross_arb_edge']} {x['arb_direction']}")
    print("   unmatched P:", [m["title"][:50] for m in a["top_unmatched_high_volume"]["polymarket"][:4]])
    print("   unmatched K:", [m["title"][:50] for m in a["top_unmatched_high_volume"]["kalshi"][:4]])
    print("   summary:", a["summary"])
    assert a["coverage"]["matches"] > 0 and len(a["pairs"]) <= 20
    t1 = time.time(); a2 = await scanner.cross_venue_arb(min_spread_bps=200, limit=5)
    print(f"   cached re-call min_spread_bps=200 ({time.time()-t1:.3f}s) cached={a2['cached']} stats={a2['stats']}")
    assert all((x["spread_bps"] or 0) >= 200 for x in a2["pairs"]) and len(a2["pairs"]) <= 5

    for v in ("all", "polymarket", "kalshi"):
        t0 = time.time()
        m = await scanner.high_conviction_movers(v)
        json.dumps(m, allow_nan=False)
        print(f"== high-conviction-movers venue={v} ({time.time()-t0:.2f}s) coverage={m['coverage']} errors={m['upstream_errors']}")
        for key in ("top_by_volume_24h", "high_conviction", "biggest_24h_movers", "tightest_spread_liquid"):
            print(f"   {key}:", [(r["venue"][0], r["title"][:45], r["prob"], r["change_24h"], r["volume_24h"]) for r in m[key][:3]])
        print("   cats:", [(c["category"], c["markets"]) for c in m["by_category"][:6]])
        print("   summary:", m["summary"])
        assert m["top_by_volume_24h"]
    try:
        await scanner.high_conviction_movers("foo"); print("   bad venue: NO ERROR?!")
    except LookupError as e:
        print("   bad venue -> LookupError (400):", e)

    for kw in ({}, {"topic": "crypto"}, {"topic": "politics"}, {"query": "fed"}, {"query": "bitcoin"}):
        t0 = time.time()
        b = await scanner.event_consensus_brief(**kw)
        json.dumps(b, allow_nan=False)
        print(f"== event-consensus-brief {kw} ({time.time()-t0:.2f}s) totals={b['venue_totals']} consensus={len(b['cross_venue_consensus'])} alerts={len(b['venue_disagreement_alerts'])}")
        for c in b["cross_venue_consensus"][:3]:
            print("   cons:", c["polymarket_title"][:60], c["polymarket_prob"], c["kalshi_prob"], c["consensus_prob"])
        print("   brief:", b["agent_brief"])
        assert b["agent_brief"]

    # graceful degradation
    orig_k, orig_p = scanner._load_kalshi, scanner._load_polymarket
    async def boom_k(): raise RuntimeError("simulated kalshi outage")
    async def boom_p(): raise RuntimeError("simulated polymarket outage")
    scanner._load_kalshi = boom_k
    scanner._cache.clear()
    m = await scanner.high_conviction_movers("polymarket"); print("== kalshi down: movers polymarket ok", m["coverage"])
    a = await scanner.cross_venue_arb(); print("== kalshi down: arb errors", a["upstream_errors"], "|", a["summary"])
    b = await scanner.event_consensus_brief(); print("== kalshi down: brief errors", b["upstream_errors"])
    scanner._load_polymarket = boom_p
    scanner._cache.clear()
    try:
        await scanner.high_conviction_movers(); print("   both down: NO ERROR?!")
    except RuntimeError as e:
        print("   both down -> RuntimeError (502):", str(e)[:120])
    scanner._load_kalshi, scanner._load_polymarket = orig_k, orig_p
    print("peak rss MB", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    print("HANDLERS OK")

asyncio.run(main())
