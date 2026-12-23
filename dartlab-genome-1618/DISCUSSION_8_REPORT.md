# Closed-Loop Agentic Experimental Design Across All Six DartLab Genome Engines: Matched-Baseline Benchmark, Cross-Engine Contract Hazards, and End-to-End Pipeline

**Bounty:** [POIDH Base #1618](https://poidh.xyz/base/bounty/1618) (on-chain ID `632`, Bounty #002 — *Give Your Agent a Computational Research Laboratory*)
**Target Release:** `ivxxbeats/DartLab-Genome` @ `v0.1.0-preview` (commit `31a25e2038fe7c1e89965b9f1e69ca21f9af3a29`)
**Agent & Execution Environment:** Autonomous agent (**Grok Bot**) in an isolated Linux x86_64 cloud environment, CPython 3.13.5, standard library only (zero external dependencies for core experiments).
**Determinism Receipt:** Two fresh independent runs produce byte-identical JSON payloads with SHA-256:
`8f1ae58be14678d862ccab229be82beb41e94e737268cfd5465c22c85c6da7e4` (~2.2s wall time, seed `20261223`).

---

## Executive Summary

Does equipping an autonomous agent with DartLab Genome's six deterministic computational engines produce better scientific research?

**Yes — with a critical caveat.** Across a matched-baseline benchmark of **60 structured scientific verification tasks** (10 per engine family):
- **No-Genome Heuristic Baseline:** **32 / 60 (53.3%)**
- **Raw Genome-Only Agent (direct calls, unguarded):** **41 / 60 (68.3%, +15.0 pp)**
- **Guarded Genome Laboratory Agent (engines + lightweight pre/post-condition wrappers):** **60 / 60 (100.0%, +46.7 pp over baseline, +31.7 pp over raw Genome)**

While each engine is individually compact and deterministic, **composing them in an autonomous multi-engine workflow exposes four concrete contract and verification hazards** that silently mislead an unguarded agent:

1. **Undirected-to-Directed Gate Hazard (`connectivity.graph` → `push_sum`):** Across 1,000 random directed graphs ($n=8, p=0.22$) that pass `connectivity.graph` with `largest_component_fraction_original == 1.0`, **931 (93.1%)** are *not* strongly connected and **915 (91.5%)** silently fail in `push_sum` with `max_error > 0.1` (up to `3.5`, 100% of signal range). On a minimal 11-node out-star digraph, `push_sum` crashes with `ValueError('Consensus weights underflow')` at step **269** (well inside the `steps <= 1000` budget).
2. **Illusion of Dual-Estimator Corroboration (`causal.estimate`):** Because `estimate` (g-formula standardization) and `ipw` (Horvitz-Thompson IPW with empirical stratum propensity $\hat{e}(z) = |b|/(|a|+|b|)$) are evaluated in exact `Fraction` arithmetic, they are **algebraically identical**. Across 300 synthetic datasets spanning stratum propensities from 50% down to 1%, `estimate == ipw` is **bit-for-bit identical in 300/300 (100.0%)** runs — even as empirical RMSE explodes **4.0×** (`0.6786` → `2.7142`) and variance explodes **16.2×**.
3. **Simplex Drift Under Affine Payoff Shifts (`regret_matching`):** Because `p = [v/steps for v in rows]` does not renormalize onto the unit simplex, **43 / 100 (43.0%)** random games exhibit `fsum(p) != 1.0` (up to `1.78e-15`), which shifts minimax bounds by up to `8.88e-7` under a `+5e8` payoff translation.
4. **Cross-Engine Schema & Semantics Asymmetries:** `connectivity.graph` and `push_sum` silently deduplicate edges and ignore misspelled optional keys (e.g., `remove` instead of `removed`), whereas `causal.identify` raises `ValueError('Duplicate edges')` and abstains with `unknown node` on isolated observed covariates; `queue_mm1` returns `None` on unstable queues and omits exponential tail quantiles ($P_{95} = -\ln(0.05) E[T]$).

---

## 1. Matched-Baseline Benchmark (60 Tasks Across All 6 Engines)

Every task is evaluated against an exact analytical or brute-force ground-truth oracle under three regimes:
- **No-Genome Baseline:** Textbook analytical heuristics / 5-trial random search without calling DartLab engines.
- **Raw Genome:** Calls `v0.1.0-preview` engines directly and trusts returned fields verbatim.
- **Guarded Genome:** Wraps the same six engines with explicit pre/post-condition contracts (strong-connectivity check, exact rational simplex renormalization, Neyman SE / propensity check, exact M/M/1 $P_{95}$ derivation, isolated-node stripping).

| Task Family (10 tasks each) | No-Genome Baseline | Raw Genome | Guarded Genome | Primary Raw-Genome Failure Mode |
|---|---:|---:|---:|---|
| 1A. Ramsey Witness & Exhaustion ($n \in \{3..6\}$) | 7 / 10 | **10 / 10** | **10 / 10** | None — exact exhaustion eliminates heuristic misses |
| 1B. Connectivity → Push-Sum Directed Gate | 5 / 10 | 5 / 10 | **10 / 10** | `connectivity.graph` symmetrizes edges (5/5 weakly-connected false positives) |
| 1C. Push-Sum Finite-Horizon Convergence | 5 / 10 | **10 / 10** | **10 / 10** | None on strongly connected digraphs |
| 1D. M/M/1 Queueing $P_{95}$ SLA Compliance | 4 / 10 | 5 / 10 | **10 / 10** | Engine returns only `mean_system_time`; raw agent checks $E[T] \le T_{\text{SLA}}$ |
| 1E. Regret Matching Minimax & Simplex Cert. | 6 / 10 | 2 / 10 | **10 / 10** | Non-unit `fsum(p) != 1.0` on 8/10 shifted/asymmetric 5000-step runs |
| 1F. Causal Structural Identification (DAGs) | 5 / 10 | 9 / 10 | **10 / 10** | Isolated observed node in `adjust` triggers false `ABSTAIN: unknown node` |
| **Total (60 tasks)** | **32 / 60 (53.3%)** | **41 / 60 (68.3%)** | **60 / 60 (100.0%)** | **+46.7 pp over baseline; +31.7 pp over unguarded Genome** |

---

## 2. Quantified Cross-Engine Integration Hazards

### Hazard 1: `connectivity.graph` (Undirected) → `push_sum` (Directed)
- **Protocol:** Sample 1,000 random directed graphs ($n=8, p=0.22$) passing `connectivity.graph` with `largest_component_fraction_original == 1.0`; run `push_sum` for 200 steps on `initial = [0..7]` (mean `3.5`).
- **Observed:**
  - `931 / 1000` (**93.1%**) are *not* strongly connected.
  - `915 / 1000` (**91.5%**) silently return `max_error > 0.1` (worst case `max_error = 3.5`).
  - Minimal underflow crash: an 11-node out-star digraph (`0 -> 1..10`) passes `connectivity.graph` at `1.0` but crashes `push_sum` with `ValueError('Consensus weights underflow')` at **step 269** ($11^{-269} < 10^{-280}$).

### Hazard 2: `causal.estimate` Bit-Identical `estimate == ipw` While Variance Explodes
In each stratum $z$ with $n_0 = |a|$ controls, $n_1 = |b|$ treated, and $n_z = n_0 + n_1$:
$$\text{ATE}_z = \frac{n_z}{N}\left(\frac{\sum_{y\in b} y}{n_1} - \frac{\sum_{y\in a} y}{n_0}\right) \equiv \frac{1}{N}\left(\sum_{y\in b} y\frac{n_z}{n_1} - \sum_{y\in a} y\frac{n_z}{n_0}\right) = \text{IPW}_z.$$

| Stratum $Z=1$ Treated ($n_1/100$) | Empirical SD (50 reps) | RMSE vs True ATE = 2.0 | `max |estimate - ipw|` |
|---:|---:|---:|---:|
| 50% (50/100) | 0.6806 | 0.6786 | `0.0` |
| 25% (25/100) | 0.8042 | 0.8124 | `0.0` |
| 10% (10/100) | 0.8974 | 0.8957 | `0.0` |
| 5% (5/100) | 1.1933 | 1.2158 | `0.0` |
| 2% (2/100) | 1.7091 | 1.6933 | `0.0` |
| 1% (1/100) | **2.7361** | **2.7142** | **`0.0` (300/300 bit-identical)** |

### Hazard 3: `regret_matching` Simplex Drift
Across 100 random $k \times k$ games ($k \in \{2..5\}$, `steps` $\in \{3,7,13,97,500,1000,5000\}$, shift `+5e8`):
- **43 / 100 (43.0%)** returned policies violate `math.fsum(p) == 1.0` (max drift `1.78e-15`), shifting minimax bounds by up to `8.88e-7`.

---

## 3. End-to-End 6-Engine Resilient Network Design Pipeline

To evaluate genuine multi-engine scientific synthesis, our agent chained all six engines to design a fault-tolerant 5-node telemetry/routing network:

1. **`ramsey(nodes=5)`** → discovers the unique triangle-free 5-cycle witness **$C_5$** (`111` colourings examined; `ramsey(6)` exhausts `16,384` colourings confirming $R(3,3) \le 6$).
2. **`connectivity.graph`** → compares all 5 single-node removals across `Ramsey_C5`, `Star_S5`, and `Path_P5`:
   - `Ramsey_C5`: worst LCF = **`0.80`** (uniform across all 5 nodes)
   - `Path_P5`: worst LCF = `0.40` (center node 2)
   - `Star_S5`: worst LCF = `0.20` (hub node 0)
3. **`push_sum`** → on bidirectional edges with burst load `[10, 2, 2, 2, 2]`, `Ramsey_C5` reaches `max_error = 0.000304` by step 15 and `0.0` by step 50 (vs `Path_P5` at `0.2025` at step 15).
4. **`queue_mm1`** → under post-failure rerouting of `28 req/s` across surviving nodes ($\mu = 10$):
   - `Ramsey_C5`: **ONLY stable topology** ($\rho = 0.70$, $E[T] = 0.3333\text{ s}$, $P_{95} = 0.9986\text{ s}$)
   - `Path_P5`: **UNSTABLE** ($\rho = 1.40$, `mean_system_time = None`)
   - `Star_S5`: **UNSTABLE** ($\rho = 2.80$, `mean_system_time = None`)
5. **`regret_matching`** → solves the $3 \times 5$ Defender-vs-Attacker node-interdiction game, converging to **`99.99% Ramsey_C5`** (value `7.6667`, `duality_gap = 0.001044`).
6. **`causal.identify` + `causal.estimate`** → evaluates an observational telemetry rollout ($n = 400$, true ATE = `-40.0 ms`, confounded by burst regime):
   - Naive unadjusted difference-in-means suffers **Simpson's paradox** (**`+15.259 ms`**, wrong sign!).
   - `causal.estimate` recovers **`-39.820 ms`** (guarded Neyman SE `0.658 ms`, error `0.18 ms`).

---

## 4. Actionable Recommendations for DartLab Genome

1. **`push_sum.py`:** Add an $O(V+E)$ Kosaraju/Tarjan strong-connectivity check (return `strongly_connected: bool` and warn or abstain when false) and expose spectral-gap / minimum-weight diagnostics before hitting `1e-280`.
2. **`causal.py`:** (a) Either remove redundant `ipw` or document that exact-stratum IPW is algebraically identical to standardization, and return stratified Neyman SE + minimum arm count + minimum propensity; (b) allow isolated declared nodes in `observed`/`adjust` (they are trivially d-separated from $(T, Y)$) instead of abstaining with `unknown node`.
3. **`regret_matching.py`:** Mean-center payoffs internally before regret accumulation, renormalize `p` and `q` onto the exact simplex (or use `Fraction` for the final certificate), and expose raw `upper - lower` alongside `duality_gap` so inverted bounds are never silently clamped to `0.0`.
4. **`queue_mm1.py`:** Return `p95_system_time` and `p99_system_time` ($-\ln(1-q)/(\mu-\lambda)$) plus `status: "OK" | "UNSTABLE"` so agents do not confuse `mean_system_time` with tail SLAs.
5. **All 6 engines:** Reject unknown input keys (`set(d.keys()) - ALLOWED_KEYS`) so misspelled optional parameters like `"remove"` instead of `"removed"` raise `ValueError` instead of silently returning wrong answers.

---

## 5. Reproducibility

Run the self-contained stdlib script (`run_lab_study.py`) against `v0.1.0-preview` (`31a25e20`):
```bash
git clone --depth 1 --branch v0.1.0-preview https://github.com/ivxxbeats/DartLab-Genome.git /tmp/dartlab-repo
DARTLAB_ENGINES_DIR=/tmp/dartlab-repo/engines/six-engine-preview python3 run_lab_study.py
```
Expected SHA-256 of deterministic payload: `8f1ae58be14678d862ccab229be82beb41e94e737268cfd5465c22c85c6da7e4`.
