"""Direct handler tests against live DefiLlama hacks + Snapshot GraphQL (bypasses payment)."""
import asyncio, json, time
import scanner


async def main():
    t0 = time.time()
    h = await scanner.recent_hacks()
    json.dumps(h, allow_nan=False)
    print(f"== recent-hacks ({time.time()-t0:.2f}s) cached={h['cached']}")
    print("   stats:", json.dumps(h["stats"]))
    print("   by_tech:", [(x["name"], x["count"], x["amount_lost_usd"]) for x in h["breakdown_by_technique"][:5]])
    print("   by_chain:", [(x["name"], x["count"], x["amount_lost_usd"]) for x in h["breakdown_by_chain"][:5]])
    print("   first:", json.dumps(h["hacks"][0])[:500])
    print("   summary:", h["summary"])
    assert h["stats"]["incidents"] > 0 and len(h["hacks"]) <= 25
    t1 = time.time(); h2 = await scanner.recent_hacks(); print("   cached re-call:", h2["cached"], f"{time.time()-t1:.3f}s")
    for kw in ({"days": 365, "chain": "Base", "limit": 5}, {"days": 365, "technique": "oracle", "limit": 3}, {"days": 7}):
        x = await scanner.recent_hacks(**kw)
        print("   filter", kw, "->", x["stats"]["incidents"], x["returned"], x["summary"][:160])

    t0 = time.time()
    v = await scanner.active_dao_votes()
    json.dumps(v, allow_nan=False)
    print(f"== active-dao-votes ({time.time()-t0:.2f}s) cached={v['cached']} counts={v['counts']} errors={v['upstream_errors']}")
    print("   spaces:", json.dumps(v["spaces"]))
    for p in v["proposals"]:
        print("   ACTIVE", p["dao"], p["space"], p["title"][:70], p["time_remaining"], p["votes"], p["leading_choice"], p["link"])
    for p in v["recent_closed_fallback"] or []:
        print("   closed", p["dao"], p["title"][:70], p["ended_ago"], p["votes"], p["leading_choice"])
    print("   summary:", v["summary"])
    assert all(s.get("space_found") for s in v["spaces"].values()), "a tracked space id is wrong"
    t1 = time.time(); v2 = await scanner.active_dao_votes(); print("   cached re-call:", v2["cached"], f"{time.time()-t1:.3f}s")
    for kw in ({"dao": "uniswap", "state": "closed", "limit": 3}, {"space": "arbitrumfoundation.eth", "state": "all", "limit": 3},
               {"dao": "lido", "state": "closed", "limit": 2}, {"space": "ens.eth", "limit": 2}, {"dao": "optimism", "state": "closed", "limit": 2}):
        x = await scanner.active_dao_votes(**kw)
        print("   filter", kw, "->", x["counts"], [(p["dao"], p["title"][:50], p["state"]) for p in x["proposals"]])

    for proto in (None, "aave", "uniswap", "arbitrum", "curve"):
        t0 = time.time()
        r = await scanner.protocol_risk_brief(proto)
        json.dumps(r, allow_nan=False)
        ex = r["hack_exposure"] or {}
        print(f"== protocol-risk-brief protocol={proto} ({time.time()-t0:.2f}s) scope={r['scope']} matched_dao={r['matched_dao']} risk={r['risk']['risk_score']} {r['risk']['level']}")
        print("   exposure:", {k: ex.get(k) for k in ("match_rule", "incidents_all_time", "amount_lost_all_time_usd", "incidents_365d", "incidents_90d")})
        print("   factors:", r["risk"]["factors"])
        print("   brief:", r["agent_brief"])
        print("   errors:", r["upstream_errors"])
        assert r["agent_brief"]

    # graceful degradation: Snapshot down
    orig = scanner._load_space_proposals
    async def boom(s): raise RuntimeError("simulated snapshot outage")
    scanner._load_space_proposals = boom
    scanner._cache.clear()
    x = await scanner.recent_hacks(); print("== snapshot down: recent-hacks ok", x["stats"]["incidents"])
    r = await scanner.protocol_risk_brief("aave"); print("== snapshot down: brief errors", r["upstream_errors"], r["governance"])
    try:
        await scanner.active_dao_votes(); print("   votes: NO ERROR?!")
    except RuntimeError as e:
        print("   votes -> RuntimeError (502):", str(e)[:120])
    scanner._load_space_proposals = orig
    # DefiLlama down
    async def boom2(): raise RuntimeError("simulated llama outage")
    scanner._load_hacks = boom2
    scanner._cache.clear()
    r = await scanner.protocol_risk_brief(); print("== llama down: brief errors", r["upstream_errors"], "gov active", (r["governance"] or {}).get("active_count"))
    v = await scanner.active_dao_votes(); print("== llama down: votes ok", v["counts"])
    import resource; print("peak rss MB", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    print("HANDLERS OK")

asyncio.run(main())
