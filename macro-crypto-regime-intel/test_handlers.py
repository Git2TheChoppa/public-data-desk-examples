"""Direct handler tests against live US Treasury + Kraken/Coinbase/Hyperliquid public APIs (bypasses payment)."""
import asyncio, json, time
import scanner


async def main():
    t0 = time.time()
    t = await scanner.treasury_yield_curve()
    json.dumps(t, allow_nan=False)
    print(f"== treasury-yield-curve ({time.time()-t0:.2f}s) record_date={t.get('record_date')} errors={t['upstream_errors']}")
    print("   yields:", {k: v["yield_pct"] for k, v in t["par_yield_curve_pct"].items()})
    print("   10y changes:", t["par_yield_curve_pct"]["10y"]["change_bp"], "cmp dates", t["comparison_dates"])
    print("   slopes:", t["slopes_bp"], t["inversion"], t["ten_year"])
    print("   real:", t.get("real_yields_tips", {}).get("record_date"), t.get("real_yields_tips", {}).get("breakeven_inflation_pct"))
    print("   avg:", json.dumps(t.get("fiscal_data_average_rates"))[:600])
    print("   debt:", t.get("total_public_debt"))
    print("   pressure:", t["yield_pressure"])
    print("   summary:", t["summary"])
    assert t["par_yield_curve_pct"]["10y"]["yield_pct"] is not None
    t1 = time.time(); t2 = await scanner.treasury_yield_curve(); print("   cached re-call:", t2["cached"], f"{time.time()-t1:.3f}s")

    t0 = time.time()
    b = await scanner.crypto_spot_breadth()
    json.dumps(b, allow_nan=False)
    print(f"== crypto-spot-breadth ({time.time()-t0:.2f}s) sources_ok={b['sources_ok']} errors={b['upstream_errors']}")
    print("   breadth:", json.dumps(b["breadth"]))
    for a in b["assets"]:
        print("   ", a["symbol"], a["price_usd"], a["change_pct_24h"], a["change_source"], a["spot_volume_24h_usd"], (a["hyperliquid_perp"] or {}).get("funding_annualized_pct"))
    print("   posture:", json.dumps(b["hyperliquid_posture"])[:700])
    print("   summary:", b["summary"])
    assert b["breadth"]["assets_covered"] >= 15
    t1 = time.time(); b2 = await scanner.crypto_spot_breadth(); print("   cached re-call:", b2["cached"], f"{time.time()-t1:.3f}s")

    t0 = time.time()
    r = await scanner.macro_regime_snapshot()
    json.dumps(r, allow_nan=False)
    print(f"== macro-regime-snapshot ({time.time()-t0:.2f}s)")
    print("   regime:", r["regime"])
    print("   drivers:", r["key_drivers"])
    print("   treasury:", json.dumps(r["treasury"])[:600])
    print("   agent_summary:", r["agent_summary"])
    print("   errors:", r["upstream_errors"])
    assert r["regime"]["classification"] in ("risk_on", "neutral", "risk_off")

    # fallback: simulate Kraken + Coinbase failure
    orig_k, orig_c = scanner._kraken, scanner._coinbase
    async def boom(c): raise RuntimeError("simulated outage")
    scanner._kraken, scanner._coinbase = boom, boom
    scanner._cache.pop("crypto", None)
    b3 = await scanner.crypto_spot_breadth()
    print("== fallback (kraken+coinbase down):", b3["sources_ok"], b3["upstream_errors"], b3["breadth"]["assets_covered"], b3["assets"][0]["change_source"])
    scanner._kraken, scanner._coinbase = orig_k, orig_c
    # fallback: simulate HL down
    orig_h = scanner._hyperliquid
    scanner._hyperliquid = boom
    scanner._cache.pop("crypto", None)
    b4 = await scanner.crypto_spot_breadth()
    r4 = await scanner.macro_regime_snapshot()
    print("== fallback (hyperliquid down):", b4["sources_ok"], b4["upstream_errors"], "regime", r4["regime"])
    scanner._hyperliquid = orig_h
    import resource; print("peak rss MB", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    print("HANDLERS OK")

asyncio.run(main())
