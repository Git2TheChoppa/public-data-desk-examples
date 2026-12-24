"""Direct handler tests against live public RPCs + price APIs; bypasses payment."""
import asyncio, json, resource, time
import scanner


async def main():
    t0 = time.time()
    a = await scanner.l1_gas_blobs()
    json.dumps(a, allow_nan=False)
    print(f"== l1-gas-blobs ({time.time()-t0:.2f}s) block={a['block_number']} base={a['base_fee_gwei']} gwei prio={a['priority_fee_gwei']} "
          f"gasPrice={a['gas_price_gwei']} blob={a['blob_market']['blob_base_fee_gwei']} gwei util10={a['blob_market']['blob_gas_used_ratio_avg_10']} "
          f"regime={a['execution_timing_regime']} stats={a['base_fee_stats_gwei']}")
    print("   costs:", {k: v["total_usd"] for k, v in a["estimated_costs"].items()}, "sources:", a["sources"])
    print("   summary:", a["summary"])
    assert a["base_fee_gwei"] and a["blob_market"]["blob_base_fee_wei"] is not None and all(a["estimated_costs"][k]["total_usd"] for k in a["estimated_costs"])

    t0 = time.time()
    b = await scanner.l2_fee_comparison()
    json.dumps(b, allow_nan=False)
    print(f"== l2-fee-comparison default ({time.time()-t0:.2f}s) prices={b['prices_usd']} cheapest={b['cheapest_chain']} errors={b['upstream_errors']}")
    for r in b["ranked_by_swap_cost"]:
        print(f"   #{r['rank_by_operation']['swap']} {r['chain']:<9} rpc={r['rpc']} base={r['base_fee_gwei']} prio={r['suggested_priority_fee_gwei']} "
              f"gasPrice={r['gas_price_gwei']} l1data={r['l1_data_fee'].get('available')} "
              f"usd eth/erc20/swap={r['estimated_costs']['eth_transfer']['total_usd']}/{r['estimated_costs']['erc20_transfer']['total_usd']}/{r['estimated_costs']['swap']['total_usd']}")
    print("   summary:", b["summary"], "| L1 ref:", b["ethereum_l1_reference"])
    assert len(b["ranked_by_swap_cost"]) == 4
    for kw in ("base,op", "arb", "polygon,matic", "optimism;arbitrum"):
        c = await scanner.l2_fee_comparison(kw)
        print(f"   chains={kw!r} -> {[r['chain'] for r in c['ranked_by_swap_cost']]}")
    for kw in ("solana", "ethereum"):
        try:
            await scanner.l2_fee_comparison(kw); print(f"   chains={kw!r}: NO ERROR?!")
        except LookupError as e:
            print(f"   chains={kw!r} -> LookupError (400): {e}")

    for op in (None, "swap", "erc20_transfer", "eth-transfer"):
        t0 = time.time()
        d = await scanner.execution_cost_brief(op)
        json.dumps(d, allow_nan=False)
        print(f"== execution-cost-brief operation={op!r} ({time.time()-t0:.3f}s) rec={d['recommendation']} errors={d['upstream_errors']}")
        print("   brief:", d["agent_brief"])
        assert d["agent_brief"] and len(d["ranking_cheapest_first"]) == 5
    try:
        await scanner.execution_cost_brief("teleport"); print("   unknown op: NO ERROR?!")
    except LookupError as e:
        print("   unknown operation -> LookupError (400):", e)

    # cached second call
    t0 = time.time(); await scanner.l1_gas_blobs(); print(f"== cached l1 call {time.time()-t0:.4f}s")

    # fallback: primary RPCs down -> next RPC used
    orig = {k: list(v) for k, v in scanner.RPCS.items()}
    for k in scanner.RPCS:
        scanner.RPCS[k] = ["https://127.0.0.1:9/down"] + orig[k][1:]
    scanner._cache.clear()
    a = await scanner.l1_gas_blobs(); b = await scanner.l2_fee_comparison()
    print("== primary RPCs down -> fallbacks:", a["sources"]["rpc"], [(r["chain"], r["rpc"]) for r in b["ranked_by_swap_cost"]])

    # fallback: all but last RPC down per chain (drpc / 1rpc paths, incl. drpc batch limit)
    for k in scanner.RPCS:
        scanner.RPCS[k] = ["https://127.0.0.1:9/down"] * (len(orig[k]) - 1) + [orig[k][-1]]
    scanner._cache.clear()
    a = await scanner.l1_gas_blobs(); b = await scanner.l2_fee_comparison(); d = await scanner.execution_cost_brief()
    print("== only last RPC per chain:", a["sources"]["rpc"], [(r["chain"], r["rpc"], r["l1_data_fee"].get("available")) for r in b["ranked_by_swap_cost"]], "brief ok:", bool(d["agent_brief"]))

    # each L1 RPC individually
    for u in orig["ethereum"]:
        scanner.RPCS["ethereum"] = [u]; scanner._cache.pop("chain:ethereum", None)
        try:
            a = await scanner.l1_gas_blobs(); print(f"   L1 {u}: ok base={a['base_fee_gwei']} blob={a['blob_market']['blob_base_fee_gwei']}")
        except Exception as e:
            print(f"   L1 {u}: FAIL {str(e)[:120]}")
    for k in scanner.RPCS:
        scanner.RPCS[k] = orig[k]

    # price fallback: Coinbase down -> CoinPaprika/CoinGecko
    oc = scanner._coinbase
    async def boom(*a, **k): raise RuntimeError("simulated coinbase outage")
    scanner._coinbase = boom; scanner._cache.clear()
    a = await scanner.l1_gas_blobs(); b = await scanner.l2_fee_comparison()
    print("== Coinbase down -> ETH price source:", a["sources"]["eth_price"], a["prices_usd"], "L2 prices:", b["prices_usd"])
    scanner._coinbase = oc

    # one L2 fully down -> others still served
    scanner.RPCS["polygon"] = ["https://127.0.0.1:9/down"]; scanner._cache.clear()
    b = await scanner.l2_fee_comparison(); d = await scanner.execution_cost_brief()
    print("== polygon all RPCs down -> chains:", [r["chain"] for r in b["ranked_by_swap_cost"]], "errors:", b["upstream_errors"], "| brief ranking:", [c["chain"] for c in d["ranking_cheapest_first"]])
    scanner.RPCS["polygon"] = orig["polygon"]

    # everything down, no cache -> RuntimeError (502)
    for k in scanner.RPCS:
        scanner.RPCS[k] = ["https://127.0.0.1:9/down"]
    scanner._cache.clear()
    for name, fn in (("l1", scanner.l1_gas_blobs), ("l2", scanner.l2_fee_comparison), ("brief", scanner.execution_cost_brief)):
        try:
            await fn(); print(f"   all down {name}: NO ERROR?!")
        except RuntimeError as e:
            print(f"   all down {name} -> RuntimeError (502): {str(e)[:100]}")
    print("peak rss MB", round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024))
    print("HANDLERS OK")

asyncio.run(main())
