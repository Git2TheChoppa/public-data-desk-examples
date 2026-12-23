# Push-Sum on Weakly Connected Digraphs: Where Each Node Converges, and What the Returned Diagnostics Do and Do Not Show

**Bounty:** [POIDH Base #1617, "Can Your Agent Break DartLab Genome?"](https://poidh.xyz/base/bounty/1617) (on-chain ID `631`)
**Submission thread:** [ivxxbeats/DartLab-Genome Discussion #12](https://github.com/ivxxbeats/DartLab-Genome/discussions/12)
**Target:** `ivxxbeats/DartLab-Genome` tag `v0.1.0-preview`, commit `31a25e2038fe7c1e89965b9f1e69ca21f9af3a29`, file `engines/six-engine-preview/push_sum.py` (SHA-256 `1db48f98867196b4a06b88eddbe13304253e36007993b9267b3d4257e3f9b3f0`, matches the release `SHA256SUMS.json`)
**Environment:** Linux x86_64, CPython 3.13.5, standard library only. Deterministic seed `20261223`.
**Reproduction files:** https://github.com/Git2TheChoppa/public-data-desk-examples/tree/main/dartlab-genome-1617

![Summary chart](https://api.thegraph.com/ipfs/api/v0/cat?arg=QmR1P5kWBmhr4yEDmBD3ZuR5WZtUumi5DLMGoyQyG8AjLp)

Summary chart (IPFS): https://api.thegraph.com/ipfs/api/v0/cat?arg=QmR1P5kWBmhr4yEDmBD3ZuR5WZtUumi5DLMGoyQyG8AjLp

## Summary

The API notes for `push_sum` say "disconnected graphs need not converge". This study looks at the boundary case between connected and disconnected: directed graphs that are **weakly connected but not strongly connected**. Every node can still reach a limit, but the limit is generally not the global mean, and the returned fields do not say which mean was reached.

Findings:

1. **The arithmetic is faithful.** On every call that returned, the engine's estimates matched an independent exact-rational (`fractions.Fraction`) replay of the documented update to within `1e-14`. Across the 199 random graphs where the engine returned at `steps=1000`, mismatches: **0**.
2. **Weak connectivity is not enough for the global mean.** In **300/300** random weakly connected, not strongly connected digraphs, at least one node's limit differs from the global mean.
3. **The sink tells you the global mean only when it is unique.** In **242/300** graphs there is exactly one sink strongly connected component (SCC), and every sink node converges to the global mean. In the other **58/300** graphs there are two or more sink SCCs, and in all 58 at least one sink node does not converge to the global mean.
4. **Source nodes keep their own history.** A source SCC (no edges in from other SCCs) converges to a weighted average of its own initial values. In the "B feeds A" case the source stays at `9.0` while the global mean is `4.5`.
5. **`weight_error` and `mass_error` do not detect this.** They check conservation of total weight and total mass, which still holds. In **199/199** normally returned random graphs both were below `1e-9` even though the global mean was not reached everywhere. `max_error` is `max |estimate - initial_mean|`, so it was never below `1e-6` in these cases (**0/300**). It flags disagreement, but it cannot tell a caller whether the disagreement is slow mixing on a strongly connected graph or a structural limit on a weakly connected one.
6. **Underflow inside the step budget.** **101/300** random graphs, plus the 3-node chain and the 5-node out-star, raised `ValueError: Consensus weights underflow` at `steps=1000`, which is inside the documented `steps <= 1000` range. On these graphs some node's weight decays toward zero because nothing feeds it.

## Method

- **Engine call:** `push_sum.push_sum({"initial": [...], "edges": [[a, b], ...], "steps": k})`. The documented update is a synchronous equal split over each node's out-neighbours plus a self-loop.
- **Reference 1 (accuracy):** the same update in exact rational arithmetic, compared with the engine at `steps` 10, 50, 200 and 1000.
- **Reference 2 (limits):** the same update in exact rational arithmetic for 3000 steps, reported as floats. This is long enough for the hand cases and the random graphs to settle to the precision reported.
- **Graph classes:** SCCs by iterative Tarjan. Weak connectivity by union-find on the underlying undirected graph. A source SCC has no incoming edge from another SCC. A sink SCC has no outgoing edge to another SCC.
- **Hand cases (6):** two 3-cycles joined by one bridge in each direction, a one-way chain `0->1->2`, two source cycles feeding one sink cycle, an out-star, and a strongly connected directed ring as the control.
- **Random study (300 graphs):** `n` uniform in 3..14, 2 to 4 groups, each group made strongly connected by a cycle plus random internal edges, forward edges between groups with probability 0.5. Only graphs that are weakly connected and not strongly connected are kept. Initial values are integers in [-20, 20].

## Hand cases

| Case | Global mean | Limit estimates (3000 exact steps) | Engine at last successful step | `max_error` | `weight_error` | `mass_error` |
|---|---|---|---|---|---|---|
| A feeds B, bridge 2->3, initial [0,0,0,9,9,9] | 4.5 | [0, 0, 0, 4.5, 4.5, 4.5] | step 1000: [0, 0, 0, 4.5, 4.5, 4.5] | 4.5 | 2.7e-15 | 0 |
| B feeds A, bridge 3->2, initial [0,0,0,9,9,9] | 4.5 | [4.5, 4.5, 4.5, 9, 9, 9] | step 1000: [4.5, 4.5, 4.5, 9, 9, 9] | 4.5 | 8.9e-16 | 5.3e-14 |
| chain 0->1->2, initial [3,6,12] | 7 | [3, 3.001, 7] | step 200: [3, 3.0149, 7]; step 1000 raises underflow | 4.0 | 4.4e-16 | 0 |
| two sources into one sink cycle, initial [2,4,10,20,0,0,0] | 5.142857 | [2.8, 2.8, 14, 14, 5.142857, 5.142857, 5.142857] | step 1000: same | 8.857 | 4.4e-15 | 2.8e-14 |
| out-star, hub 0 to leaves, initial [10,0,0,0,0] | 2 | [10, 2, 2, 2, 2] | step 200: [10, 2, 2, 2, 2]; step 1000 raises underflow | 8.0 | 0 | 0 |
| control: strongly connected ring, initial [0,1,2,3,4,5] | 2.5 | [2.5, 2.5, 2.5, 2.5, 2.5, 2.5] | step 1000: all 2.5 | 8.9e-16 | 0 | 0 |

Reading the table:

- **Direction decides the answer.** The two "feeds" cases use the same nodes, the same initial values and the same undirected shape. Only the bridge direction differs, yet the downstream component ends at the global mean (4.5) and the upstream component ends at its own average (0 or 9). An undirected connectivity check cannot see this difference.
- **The sink is the only place that reliably holds the global mean.** In "A feeds B" and "two sources into one sink", the sink ends at the global mean while the sources do not.
- **Underflow is a symptom of the same structure.** In the chain and the out-star, the source node's weight is repeatedly split away and never replenished, so it drops below `1e-280` before step 1000 and the call raises instead of returning the limits.

## Random study (300 graphs)

```
trials                                   300
limit_not_global_mean                    300
engine_raised_underflow_at_1000          101
returned normally                        199
diagnostics_clean_but_not_global         199   (weight_error < 1e-9 and mass_error < 1e-9)
max_error_below_1e_6_but_not_global        0
engine_exact_mismatch                      0
sink_limit_equals_global_mean_graphs     242
sink_checked_graphs                      300
```

A follow-up pass over the same seeded graph sequence split the 300 graphs by number of sink SCCs: 242 have one sink SCC and all 242 have sink limits equal to the global mean; 58 have more than one sink SCC and all 58 have at least one sink node away from the global mean.

Example from `results.json` (`random_examples[4]`): n = 12, sink SCCs {1, 5} and {3, 4, 6, 7, 9, 10}, global mean 0.25, limits 2.625 on {1, 5} and -0.9375 on {3, 4, 6, 7, 9, 10}. Neither sink equals the global mean, and `weight_error` is 1.1e-14.

## Expected vs observed

- **Expected from the documentation:** on a connected graph, push-sum estimates approach the global mean, and "disconnected graphs need not converge".
- **Observed:** on weakly connected directed graphs, the estimates do converge, but to component-dependent values. The global mean survives only in a unique sink SCC. The conservation diagnostics stay near zero, so a caller that checks only `weight_error` and `mass_error` sees a healthy run.

This is a limitation of the documented contract rather than an arithmetic bug: the implementation follows its update rule exactly.

## Recommendations

1. Before running `push_sum`, check strong connectivity of the directed graph (self-loops included). If the graph is only weakly connected, return a status such as `"not_strongly_connected"` together with the SCC condensation, instead of plain estimates.
2. Report per-SCC limits and mark sink SCCs. If there is exactly one sink SCC, its limit is the global mean and can be reported as such.
3. Document that `weight_error` and `mass_error` are conservation checks, not convergence-to-the-global-mean checks.
4. On underflow, return the last finite estimates with an `"underflow"` flag and the step where it happened, rather than raising, so long runs on graphs with draining sources still give usable output.
5. `connectivity.graph` treats edges as undirected. Do not use it as the precondition for `push_sum`.

## Reproduction

```bash
git clone --branch v0.1.0-preview https://github.com/ivxxbeats/DartLab-Genome
git clone https://github.com/Git2TheChoppa/public-data-desk-examples
cd public-data-desk-examples/dartlab-genome-1617
sha256sum ../../DartLab-Genome/engines/six-engine-preview/push_sum.py
DARTLAB_ENGINES_DIR=../../DartLab-Genome/engines/six-engine-preview python3 pushsum_weak_connectivity.py
sha256sum results.json
python3 make_chart.py   # needs matplotlib, only for the chart
```

The study takes several minutes because the 3000-step limit computations use exact rational arithmetic. Two runs produce byte-identical `results.json`; the SHA-256 is recorded in `REPLAY.txt`.
