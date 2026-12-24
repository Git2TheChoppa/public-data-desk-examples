"""Direct handler tests against live DexScreener + GoPlus public APIs (bypasses payment)."""
import asyncio, json
import scanner


def brief_sec(s):
    return (f"chain={s['chain']} addr={s['address']} {s['token']} score={s['risk_score']} {s['risk_level']} goplus={s['goplus']} "
            f"liq={s['market']['total_liquidity_usd']} pairs={s['market']['pairs_found']}\n   summary: {s['summary']}\n   flags: {[f['flag'] for f in s['flags']]}")


async def main():
    s = await scanner.token_security()
    print("== token-security (zero-arg)", brief_sec(s))
    assert s["token"]["symbol"] == "WETH" and s["goplus"]["available"] and s["risk_score"] is not None
    for ch, ad in [("base", scanner.DEFAULT_DD_ADDRESS), ("ethereum", "0xdAC17F958D2ee523a2206206994597C13D831ec7"),
                   ("bsc", "0x0E09FaBB73Bd3Ade0a17ECC321fD13a19e81cE82"), ("solana", None)]:
        if ad is None:
            t = await scanner.trending_boosts("solana", 1)
            ad = t["tokens"][0]["token_address"]
        s = await scanner.token_security(ch, ad)
        print(f"== token-security {ch}", brief_sec(s))
        json.dumps(s, allow_nan=False)
    s = await scanner.token_security("base", "0x6cdcb1c4a4d1c3c6d054b27ac5b77e89eafb971d")
    print("== pair address input:", s["note"], s["address"], s["token"])
    for ch, lim in [(None, None), ("base", 5), ("solana", 5), ("ink", 5)]:
        t = await scanner.trending_boosts(ch, lim)
        print(f"== trending-boosts chain={ch} limit={lim}: count={t['count']} by_chain={t['boosted_tokens_by_chain']} errors={t['enrichment_errors']}")
        for x in t["tokens"][:6]:
            print("   ", x["chain"], x.get("symbol"), "rank", x["top_boost_rank"], "liq", x.get("top_pair_liquidity_usd"), "vol24", x.get("volume_24h_usd_sum_returned_pairs"), "chg", (x.get("price_change_pct") or {}).get("h24"), x.get("quick_warnings"))
        assert ch == "base" or (t["count"] >= 1 and any("top_pair_liquidity_usd" in x for x in t["tokens"]))
        json.dumps(t, allow_nan=False)
    for ch, ad in [(None, None), ("base", scanner.DEFAULT_SECURITY_ADDRESS), ("ethereum", "0xdAC17F958D2ee523a2206206994597C13D831ec7"),
                   ("base", "0x6cdcb1c4a4d1c3c6d054b27ac5b77e89eafb971d"), ("ink", None)]:
        if ch == "ink":
            t = await scanner.trending_boosts("ink", 1)
            if not t["tokens"]:
                continue
            ad = t["tokens"][0]["token_address"]
        d = await scanner.pair_due_diligence(ch, ad)
        v = d["verdict"]; L = d["liquidity"]
        print(f"== due-diligence {d['chain']} {d['token_address']} {d['token']['symbol']}: composite={v['composite_risk_score']} {v['risk_level']} contract={v['contract_risk_score']} liq_score={v['liquidity_risk_score']} note={d['note']}")
        print(f"   pairs={L['pairs_found']} liq={L['total_liquidity_usd']} vol24={L['volume_24h_usd']} txns={L['txns_24h']} age={L['oldest_pair_age_days']}d fdv/liq={L['fdv_to_liquidity']} venues={L['venues_by_liquidity_usd']}")
        print("   ", v["verdict"], "|", v["key_reasons"], "| goplus:", d["contract_security"]["goplus_available"], d["contract_security"]["note"])
        json.dumps(d, allow_nan=False)
    for fn, args in [(scanner.token_security, ("base", "notanaddress")), (scanner.token_security, ("base!!", None)),
                     (scanner.token_security, ("base", "0x000000000000000000000000000000000000dEaD")),
                     (scanner.pair_due_diligence, ("base", "0x000000000000000000000000000000000000dEaD"))]:
        try:
            await fn(*args); print("NO ERROR for", args)
        except LookupError as e:
            print("LookupError", args, "->", e)
    import resource; print("peak rss MB", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    print("HANDLERS OK")

asyncio.run(main())
