"""Direct handler tests against live public APIs; bypasses payment."""
import asyncio, json, subprocess, sys, time
import httpx
import json, os
import perp as P

_HERE = os.path.dirname(os.path.abspath(__file__))


def seed_cg_from_snapshot():
    """If the CoinGecko derivatives list is not cached (dropped by an earlier simulation) and the live free tier is
    rate-limiting, seed it from a saved snapshot in upstream/ so later simulations don't depend on CoinGecko quota."""
    if "coingecko_derivatives" in P._cache:
        return
    p = os.path.join(_HERE, "upstream", "daf82978.json")
    if os.path.exists(p):
        P._cache["coingecko_derivatives"] = (time.monotonic(), json.load(open(p)))
        print("   (seeded CoinGecko derivatives list from saved snapshot)")

CG_KEYS = {"defillama_derivatives", "coingecko_derivatives", "btc_price", "defillama_open_interest"}


def drop(*keys):
    """Cold-cache the named sources but keep CoinGecko entries warm (free tier rate-limits repeated cold refetches)."""
    for k in keys:
        P._cache.pop(k, None)


def expire_all():
    for k in list(P._cache):
        P._cache[k] = (0.0, P._cache[k][1])


async def main():
    P._cache.clear()
    t0 = time.time()
    a = await P.perp_dex_leaders(); json.dumps(a, allow_nan=False)
    print(f"== perp-dex-leaders cold ({time.time()-t0:.2f}s) basis={a['volume_basis']} sources_ok={a['sources_ok']} errors={a['upstream_errors']}")
    print(f"   venues={a['venues_counted']} totals={a['totals']} concentration={a['concentration']} btc={a['btc_usd']}")
    for r in a["top_by_volume_24h"][:8]:
        print(f"   {r['rank']:2d} {r['perp_dex']:28s} 24h={r['volume_24h_usd']:>15,.0f} 7d={r['volume_7d_usd'] or 0:>16,.0f} "
              f"30d={r['volume_30d_usd'] or 0:>16,.0f} share={r['market_share_24h_pct']}% m1d={r['momentum_1d_pct']}% m7d={r['momentum_7d_pct']}% oi={r['open_interest_usd']}")
    print("   top7d:", [(r["perp_dex"], r["market_share_7d_pct"]) for r in a["top_by_volume_7d"][:5]])
    print("   top30d:", [(r["perp_dex"], r["market_share_30d_pct"]) for r in a["top_by_volume_30d"][:5]])
    print("   notes:", a["notes"])
    assert a["top_by_volume_24h"] and a["concentration"]["hhi_24h"] is not None
    assert abs(sum(r["market_share_24h_pct"] for r in a["top_by_volume_24h"]) - 100) < 1.0 or len(a["top_by_volume_24h"]) >= 20
    assert sum(1 for r in a["top_by_volume_24h"] if r["volume_7d_usd"]) >= 5, "7d volumes expected"
    assert sum(1 for r in a["top_by_volume_24h"] if r["volume_30d_usd"]) >= 5, "30d volumes expected"

    t0 = time.time()
    b = await P.hl_dydx_funding_arb(); json.dumps(b, allow_nan=False)
    print(f"== hl-dydx-funding-arb ({time.time()-t0:.2f}s) sources_ok={b['sources_ok']} errors={b['upstream_errors']}")
    print("   venues:", json.dumps(b["venues"]))
    print(f"   matched={b['matched_symbols']} liquid_matched={b['liquid_matched_symbols']}")
    for p in b["all_matched_pairs"]:
        print(f"   {p['symbol']:6s} HL={p['hyperliquid_funding_annualized_pct']:>8}% dYdX={p['dydx_funding_annualized_pct']:>8}% "
              f"spread={p['spread_annualized_pct']:>8}% ({p['spread_annualized_bps']} bps) long={p['long_venue']} short={p['short_venue']} "
              f"OI HL={p['hyperliquid_open_interest_usd']:,.0f} dYdX={p['dydx_open_interest_usd']:,.0f} liquid={p['liquid']}")
    print("   cross-dex arbs (liquid):", [(p["symbol"], p["long_venue"], p["short_venue"], p["abs_spread_annualized_pct"]) for p in b["cross_dex_funding_arb"]])
    print("   cash&carry:", [(c["venue"], c["symbol"], c["strategy"], c["carry_apr_pct"]) for c in b["cash_and_carry"][:6]])
    assert b["venues"]["hyperliquid"] and b["venues"]["dydx_v4"]
    assert b["matched_symbols"] >= 5
    for p in b["all_matched_pairs"]:
        assert (p["long_venue"], p["short_venue"]) == (("dYdX v4", "Hyperliquid") if p["spread_annualized_pct"] > 0 else ("Hyperliquid", "dYdX v4")) or p["spread_annualized_pct"] == 0
    assert all(p["liquid"] for p in b["cross_dex_funding_arb"])

    t0 = time.time()
    c = await P.perp_dex_brief(); json.dumps(c, allow_nan=False)
    print(f"== perp-dex-brief ({time.time()-t0:.3f}s) regime={c['regime']}")
    print("   arbs:", [(x["symbol"], x["long_venue"], x["short_venue"], x["abs_spread_annualized_pct"]) for x in c["top_cross_dex_funding_arbs"]])
    print("   brief:", c["agent_brief"])
    assert c["agent_brief"] and c["volume_leaders"] and c["regime"] != "unknown"

    import app
    t0 = time.time()
    res = await asyncio.gather(app.v1_perp_dex_leaders(), app.v1_hl_dydx_funding_arb(), app.v1_perp_dex_brief())
    print(f"== cold concurrent app handlers ({time.time()-t0:.2f}s) statuses={[x.status_code for x in res]}")
    assert all(x.status_code == 200 for x in res) and time.time() - t0 < 40

    orig_get, orig_post = P._get_json, P._post_json

    # dYdX down (cold) -> HL-only funding, cross-DEX omitted, brief still works
    drop("dydx")
    async def no_dydx(url):
        if url == P.DYDX_URL:
            raise RuntimeError("simulated dYdX 429")
        return await orig_get(url)
    P._get_json = no_dydx
    b = await P.hl_dydx_funding_arb(); c = await P.perp_dex_brief()
    print(f"== dYdX down -> sources_ok={b['sources_ok']} errors={b['upstream_errors']} cross={b['cross_dex_funding_arb']} "
          f"carry={len(b['cash_and_carry'])} brief_ok={bool(c['agent_brief'])}")
    assert "dydx" not in b["sources_ok"] and b["venues"]["dydx_v4"] is None and b["cross_dex_funding_arb"] == [] and b["cash_and_carry"]
    assert c["agent_brief"] and c["top_cash_and_carry"]
    P._get_json = orig_get

    # Hyperliquid down (cold) -> dYdX-only
    drop("hyperliquid", "dydx")
    async def no_hl(url, body):
        raise RuntimeError("simulated Hyperliquid outage")
    P._post_json = no_hl
    b = await P.hl_dydx_funding_arb()
    print(f"== Hyperliquid down -> sources_ok={b['sources_ok']} errors={b['upstream_errors']} dydx_markets={b['venues']['dydx_v4']['markets']} carry={len(b['cash_and_carry'])}")
    assert "hyperliquid" not in b["sources_ok"] and b["venues"]["hyperliquid"] is None
    P._post_json = orig_post

    # both funding venues down cold -> 502; leaders still served; brief degrades
    drop("hyperliquid", "dydx")
    P._post_json = no_hl
    P._get_json = no_dydx
    try:
        await P.hl_dydx_funding_arb(); print("   unexpected success"); raise AssertionError
    except RuntimeError as ex:
        print("== HL + dYdX down (cold) -> funding error (502):", str(ex)[:100])
    a = await P.perp_dex_leaders(); c = await P.perp_dex_brief()
    print(f"   leaders served leader={a['concentration']['leader']} brief regime={c['regime']} arbs={c['top_cross_dex_funding_arbs']}")
    assert a["concentration"]["leader"] and c["venue_funding_summary"] is None and c["agent_brief"]
    P._post_json = orig_post; P._get_json = orig_get

    # CoinGecko down (cold) and DefiLlama derivatives 402 -> leaders 502; funding served; brief degrades
    drop(*CG_KEYS)
    async def no_cg(url):
        if "coingecko.com/api/v3/derivatives" in url:
            raise RuntimeError("simulated CoinGecko outage")
        return await orig_get(url)
    P._get_json = no_cg
    try:
        await P.perp_dex_leaders(); print("   unexpected success"); raise AssertionError
    except RuntimeError as ex:
        print("== CoinGecko derivatives down (cold) -> leaders error (502):", str(ex)[:140])
    b = await P.hl_dydx_funding_arb(); c = await P.perp_dex_brief()
    print(f"   funding served, brief volume_leaders={c['volume_leaders']} brief_ok={bool(c['agent_brief'])}")
    assert b["matched_symbols"] and c["volume_leaders"] is None and c["agent_brief"]
    P._get_json = orig_get

    # volume charts rate-limited -> leaders still served with 24h volumes, 7d/30d null
    seed_cg_from_snapshot()
    async def no_chart(url):
        if "volume_chart" in url:
            req = httpx.Request("GET", url)
            raise httpx.HTTPStatusError("429", request=req, response=httpx.Response(429, request=req))
        return await orig_get(url)
    P._chart_cache.clear()
    P._get_json = no_chart
    a = await P.perp_dex_leaders()
    print(f"== volume charts 429 -> leader={a['concentration']['leader']} 7d={[r['volume_7d_usd'] for r in a['top_by_volume_24h'][:3]]} errors={a['upstream_errors']}")
    assert a["top_by_volume_24h"][0]["volume_24h_usd"] and all(r["volume_7d_usd"] is None for r in a["top_by_volume_24h"])
    P._get_json = orig_get

    # DefiLlama derivatives available -> used as primary
    drop(*CG_KEYS)
    async def llama_ok(url):
        if url == P.LLAMA_DERIV_URL:
            return {"protocols": [
                {"name": "Hyperliquid Perps", "category": "Derivatives", "total24h": 6e9, "total7d": 5e10, "total30d": 2.5e11, "change_1d": 5.0, "change_7d": 3.0, "chains": ["Hyperliquid L1"]},
                {"name": "Lighter Perps", "category": "Derivatives", "total24h": 2e9, "total7d": 1.4e10, "total30d": 5e10, "change_1d": -2.0, "change_7d": 8.0, "chains": ["zkLighter"]},
                {"name": "Aster Perps", "category": "Derivatives", "total24h": 1e9, "total7d": 1e10, "total30d": 5e10, "change_1d": 1.0, "change_7d": 0.0, "chains": ["Off Chain"]}]}
        return await orig_get(url)
    P._get_json = llama_ok
    a = await P.perp_dex_leaders()
    print(f"== DefiLlama derivatives available -> basis={a['volume_basis']} leader={a['concentration']['leader']} share={a['concentration']['leader_share_pct']} errors={a['upstream_errors']}")
    assert a["volume_basis"] == "defillama_derivatives_volume" and a["concentration"]["leader"] == "Hyperliquid Perps"
    P._get_json = orig_get

    # stale cache served when refresh fails
    seed_cg_from_snapshot()
    if not all(k in P._cache for k in ("coingecko_derivatives", "hyperliquid", "dydx")):
        expire_all()
        await asyncio.gather(P.perp_dex_leaders(), P.hl_dydx_funding_arb())
    for k in list(P._cache):
        P._cache[k] = (0.0, P._cache[k][1])
    async def all_down(*args, **kw):
        raise RuntimeError("simulated total outage")
    P._get_json = all_down; P._post_json = all_down
    a = await P.perp_dex_leaders(); b = await P.hl_dydx_funding_arb(); c = await P.perp_dex_brief()
    print(f"== refresh fails -> stale leaders={a['stale_cache']} {a['stale_sources']} funding={b['stale_cache']} {b['stale_sources']} brief={c['stale_cache']}")
    assert a["stale_cache"] and b["stale_cache"] and c["stale_cache"]
    assert a["top_by_volume_24h"] and b["matched_symbols"]

    # cold cache + total outage -> error
    P._cache.clear()
    for fn in (P.perp_dex_leaders, P.hl_dydx_funding_arb, P.perp_dex_brief):
        try:
            await fn(); print(f"   cold total outage {fn.__name__}: unexpected success"); raise AssertionError
        except RuntimeError as ex:
            print(f"   cold total outage {fn.__name__} -> error (502):", str(ex)[:80])
    P._get_json = orig_get; P._post_json = orig_post
    print("ALL HANDLER TESTS PASSED")


def cold():
    code = ("import asyncio,time,perp as P\n"
            "async def m():\n"
            "  t=time.time(); await asyncio.gather(P.perp_dex_leaders(), P.hl_dydx_funding_arb(), P.perp_dex_brief()); print(round(time.time()-t,2))\n"
            "asyncio.run(m())")
    print("== true cold start (fresh process, all 3 handlers):", subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip(), "s")


asyncio.run(main())
cold()
