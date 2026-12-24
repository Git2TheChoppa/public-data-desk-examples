"""Direct handler tests against live Deribit public API (bypasses payment)."""
import asyncio, json
import scanner


async def main():
    for cur in ("BTC", "ETH"):
        s = await scanner.iv_surface(cur)
        print(f"== iv-surface {cur}: index={s['index_price']} dvol={s['dvol'].get('dvol')} chg24h={s['dvol'].get('change_24h_points')} term={s['iv_term_structure']['shape']}")
        for x in s["expiries"]:
            print("   %s %6.2fd fwd=%s ATM=%s C25=%s P25=%s skew25=%s otmSkew=%s PCR=%s" % (x["expiry"], x["days_to_expiry"], x["forward_price"], x["atm_iv"], x["call_25d_iv"], x["put_25d_iv"], x["skew_25d_put_minus_call"], x["otm_skew_10pct_put_minus_call"], x["open_interest"]["put_call_ratio"]))
        assert s["expiries"] and s["dvol"]["available"] and s["index_price"] > 0
        assert all(x["atm_iv"] for x in s["expiries"])
        assert sum(1 for x in s["expiries"] if x["skew_25d_put_minus_call"] is not None) >= len(s["expiries"]) - 1

        b = await scanner.futures_basis(cur)
        print(f"== futures-basis {cur}: index={b['index_price']} perp={b['perpetual']['mark_price']} funding8h={b['perpetual']['funding_8h']} curve={b['curve']['shape']} slope={b['curve']['slope']} cached={b['cache_hit']}")
        for x in b["dated_futures"]:
            print("   %s %-6s %8.3fd mark=%s basis=%s%% apr=%s%% oi=$%s" % (x["instrument"], x["settlement_period"], x["days_to_expiry"], x["mark_price"], x["basis_pct"], x["annualized_basis_apr_pct"], format(x["open_interest_usd"] or 0, ",.0f")))
        print("   front_month", b["front_month"]["instrument"], b["front_month"]["annualized_basis_apr_pct"])
        assert b["dated_futures"] and b["perpetual"] and b["cache_hit"]
        assert all(x["days_to_expiry"] > 0 for x in b["dated_futures"])

        f = await scanner.options_flow_summary(cur)
        t = f["totals"]
        print(f"== flow {cur}: calls OI={t['call_open_interest']} puts OI={t['put_open_interest']} PCR_OI={t['put_call_oi_ratio']} vol C={t['call_volume_24h']} P={t['put_volume_24h']} PCR_vol={t['put_call_volume_ratio']} {t['positioning']}")
        print("   max pain", f["largest_oi_expiry_max_pain"], "front basis", f["front_month_futures_basis"])
        print("   top strikes", [(x["strike"], x["total_open_interest"]) for x in f["top_oi_strikes_all_expiries"][:5]])
        print("   combined", f["combined_btc_eth"], "by_currency", {c: (v["dvol"], v["totals"]["put_call_oi_ratio"]) for c, v in f["by_currency"].items()})
        assert t["call_open_interest"] > 0 and t["put_open_interest"] > 0 and f["top_oi_strikes_all_expiries"] and f["by_expiry"]
        assert f["front_month_futures_basis"] and f["dvol"]["available"]
        for o in (s, b, f):
            json.dumps(o, allow_nan=False)
    try:
        await scanner.iv_surface("SOL"); raise SystemExit("expected LookupError")
    except LookupError as e:
        print("unsupported currency ->", e)
    import resource; print("peak rss MB", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    print("HANDLERS OK")

asyncio.run(main())
