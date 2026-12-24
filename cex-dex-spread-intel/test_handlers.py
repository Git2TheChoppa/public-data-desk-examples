"""Direct handler tests against live public CEX + DEX APIs; bypasses payment."""
import asyncio, json, time
import scanner


async def main():
    t0 = time.time()
    s = await scanner.snapshot()
    print(f"== snapshot ({time.time()-t0:.2f}s) venues={s['venues_ok']} dex={s['dex_source_counts']} usdt_usd={s['usdt_usd']:.5f} "
          f"errors={s['errors']} excluded={s['excluded_quotes']}")
    assert len(s["venues_ok"]) >= 3

    t0 = time.time()
    a = await scanner.cex_dex_spreads()
    json.dumps(a, allow_nan=False)
    print(f"== cex-dex-spreads default ({time.time()-t0:.3f}s) count={a['count']} missing={a['missing']} actionable={a['actionable_count']}")
    for r in a["spreads"]:
        print(f"   #{r['rank']:<2} {r['symbol']:<6} cex_med={r['cex_median_mid']:<12} dex={r['dex']['price_usd']:<12} {r['dislocation_bps']:+8.2f} bps "
              f"{r['direction']:<12} dex={r['dex']['source']}/{r['dex']['dex']} liq={r['dex']['liquidity_usd']} net={r['arb']['net_of_fees_bps']:+.2f} {r['arb']['signal']}")
    print("   summary:", a["summary"])
    assert a["count"] >= 12 and all(r["direction"] in ("dex_premium", "cex_premium", "flat") for r in a["spreads"])

    t0 = time.time()
    b = await scanner.cross_cex_arb()
    json.dumps(b, allow_nan=False)
    print(f"== cross-cex-arb default ({time.time()-t0:.3f}s) count={b['count']} missing={b['missing']} positive={b['positive_executable_count']} actionable={b['actionable_count']}")
    for r in b["opportunities"]:
        print(f"   #{r['rank']:<2} {r['symbol']:<6} venues={r['venues']} buy {r['buy_low_venue']:<8} @ {r['buy_ask']:<12} sell {r['sell_high_venue']:<8} @ {r['sell_bid']:<12} "
              f"gross={r['gross_mid_spread_bps']:7.2f} exec={r['executable_spread_bps']:+7.2f} net={r['net_of_fees_bps']:+8.2f} {r['signal']}")
    print("   summary:", b["summary"])
    assert b["count"] >= 12

    for sym in (None, "ETH", "wbtc", "SOL-USD", "aero"):
        t0 = time.time()
        d = await scanner.execution_venue_brief(sym)
        json.dumps(d, allow_nan=False)
        print(f"== execution-venue-brief symbol={sym!r} ({time.time()-t0:.3f}s) scope={d['scope']} tokens={len(d['tokens'])}")
        print("   brief:", d["agent_brief"])
        assert d["agent_brief"] and (len(d["tokens"]) == 1 if sym else len(d["tokens"]) >= 12)

    for kw in ({"symbol": "eth", "limit": 1}, {"min_spread_bps": 10}, {"symbol": "LINK-USDT"}, {"limit": 5, "min_spread_bps": 0}):
        x = await scanner.cex_dex_spreads(**kw); y = await scanner.cross_cex_arb(**kw)
        print(f"   filters {kw}: cex-dex -> {[r['symbol'] for r in x['spreads']]} | cross-cex -> {[r['symbol'] for r in y['opportunities']]}")
    for bad in ({"symbol": "DOGE"}, {"limit": 0}, {"limit": 500}):
        for f in (scanner.cex_dex_spreads, scanner.cross_cex_arb):
            try:
                await f(**bad); print(f"   {bad}: NO ERROR?!")
            except LookupError as e:
                print(f"   {f.__name__} {bad} -> LookupError (400): {e}")
    try:
        await scanner.execution_venue_brief("DOGE"); print("   unknown symbol brief: NO ERROR?!")
    except LookupError as e:
        print("   brief unknown symbol -> LookupError (400):", e)

    t0 = time.time(); await scanner.cex_dex_spreads(); print(f"== cached call {time.time()-t0:.4f}s")

    # fallback: DexScreener down -> DeFiLlama prices
    scanner._cache.clear()
    orig = scanner._load_dexscreener
    async def down():
        raise RuntimeError("simulated dexscreener outage")
    scanner._load_dexscreener = down
    a = await scanner.cex_dex_spreads()
    print(f"== dexscreener down -> dex sources {a['dex_sources']} count={a['count']} errors={a['upstream_errors']}")
    assert a["dex_sources"]["defillama"] >= 12
    scanner._load_dexscreener = orig

    # fallback: two CEX venues down (e.g. geo-block / outage)
    scanner._cache.clear()
    oc, ok = scanner.CEX_LOADERS["coinbase"], scanner.CEX_LOADERS["kraken"]
    async def vdown():
        raise RuntimeError("simulated 403 geo-block")
    scanner.CEX_LOADERS["coinbase"], scanner.CEX_LOADERS["kraken"] = vdown, vdown
    b = await scanner.cross_cex_arb(); d = await scanner.execution_venue_brief()
    print(f"== coinbase+kraken down -> venues {b['cex_venues_ok']} count={b['count']} errors={b['upstream_errors']}")
    assert "coinbase" not in b["cex_venues_ok"] and b["count"] >= 12
    scanner.CEX_LOADERS["coinbase"], scanner.CEX_LOADERS["kraken"] = oc, ok
    print("ALL HANDLER TESTS PASSED")


asyncio.run(main())
