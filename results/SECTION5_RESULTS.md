# Section 5 experiment results — 2026-08-13

Machine: Apple M3 Pro, macOS 14.8.7, CPython 3.12.2 **running under Rosetta 2
(x86_64)** — the pollywog/CUDD extension only builds x86_64 with the toolchain on
this machine, so absolute times are conservative; native arm64 would be faster.

All raw data in this directory:

| Path | Contents |
|---|---|
| `main/runs.csv` | 8 000 records: 8 specs × 100 runs × {2D, 3D} × 5 egos, automaton backend |
| `main/steps.csv` | per-timestep latency/nodes/pending/paths for every record above |
| `main/table1_aggregate.csv` | the aggregate table below |
| `sweep/runs.csv` | horizon, hop-bound, and \|L\| sweeps on run 1 |
| `moonlight/runs.csv` | runs 1–10, automaton **and** MoonLight backends |
| `moonlight/verdicts/*.npz` | MoonLight per-location verdict signals (regression artifact) |

Reproduce:

```
uv run python -m bench.run --runs 1-100 --emit-steps --out results/main
uv run python -m bench.run --suite sweep --out results/sweep
uv run python -m bench.run --runs 1-10 --backend both --moonlight-timeout 120 --out results/moonlight
uv run python -m bench.compare --out results/moonlight --spatial
```

## Main suite (replaces Table 1)

Mean over 500 (run, ego) pairs per cell; times in seconds. `s/trace == s/step × steps × egos`
by construction — both columns come from the same pass, fixing the reconciliation
problem in the old Table 1. |Q| is states actually declared (max over runs) vs. the
static size bound.

| dim | spec | s/step | p50 | p95 | p99 | max | \|Q\| | bound | sat |
|---|---|---|---|---|---|---|---|---|---|
| 2D | φ1 establish_comms | 1.33e-2 | 1.41e-2 | 1.67e-2 | 1.92e-2 | 2.28e-1 | 102 | 41 000 | 100% |
| 2D | φ2 reach_avoid | 1.89e-5 | 1.52e-5 | 2.82e-5 | 4.06e-5 | 2.60e-3 | 3 | 1 800 | 16.4% |
| 2D | reachable_from_goal | 2.61e-5 | 7.10e-7 | 1.44e-4 | 2.03e-4 | 2.20e-3 | 12 | 4 400 | 12.8% |
| 2D | mutual_reach | 3.90e-5 | 7.06e-7 | 2.20e-4 | 2.99e-4 | 3.06e-3 | 12 | 5 200 | 5.0% |
| 2D | escape_cluster | 2.30e-6 | 7.01e-7 | 9.58e-7 | 2.95e-6 | 1.93e-3 | 1 | 1 000 | 0% |
| 2D | surround | 4.82e-6 | 7.08e-7 | 5.58e-6 | 1.47e-5 | 5.41e-3 | 1 | 2 400 | 0% |
| 2D | escape_cluster_bounded | 4.13e-5 | 6.96e-7 | 1.01e-6 | 3.78e-5 | 8.73e-3 | 52 | 20 200 | 0% |
| 2D | surround_bounded | 7.04e-5 | 6.90e-7 | 1.23e-4 | 2.45e-4 | 4.20e-2 | 52 | 22 000 | 0% |
| 3D | φ1 establish_comms | 1.30e-2 | 1.27e-2 | 1.62e-2 | 1.87e-2 | 2.27e-1 | 102 | 3 280 | 100% |
| 3D | φ2 reach_avoid | 1.37e-5 | 1.05e-5 | 2.03e-5 | 2.82e-5 | 1.35e-3 | 3 | 144 | 39.4% |
| 3D | reachable_from_goal | 2.45e-5 | 7.12e-7 | 1.36e-4 | 1.98e-4 | 7.78e-3 | 12 | 352 | 6.0% |
| 3D | mutual_reach | 3.96e-5 | 7.08e-7 | 2.14e-4 | 3.40e-4 | 2.08e-2 | 12 | 416 | 6.0% |
| 3D | escape_cluster | 2.19e-6 | 7.01e-7 | 8.53e-7 | 2.44e-6 | 1.58e-3 | 1 | 80 | 0% |
| 3D | surround | 6.77e-6 | 2.21e-6 | 1.51e-5 | 2.92e-5 | 5.64e-3 | 1 | 192 | 0% |
| 3D | escape_cluster_bounded | 3.97e-5 | 6.96e-7 | 8.39e-7 | 2.19e-6 | 7.31e-3 | 52 | 1 616 | 0% |
| 3D | surround_bounded | 1.36e-4 | 2.01e-5 | 4.25e-4 | 7.65e-4 | 1.91e-2 | 52 | 1 760 | 0% |

Observations:

* Per-step cost spans 2.3 µs – 13.3 µs across specs except φ1, whose bounded
  `F[0,100]` unrolls to |Q| = 102 and costs ~13 ms/step. Declared |Q| sits 1–3
  orders of magnitude below the static bound everywhere — the measured answer to
  "not encountered in practice".
* p50 ≪ mean for the reach-family specs: most steps are sub-microsecond and the
  tail (p99, max) is where path enumeration happens. Percentiles, not means, are
  the honest latency story.
* Satisfaction is mixed (0–100%) rather than degenerate, so the verdicts carry
  information.

## Sweeps (run 1, 2D)

**Horizon** `F[0,h]` in φ1, |L| = 100: |Q| and formula size grow linearly with h
(3→102 states for h 1→100); per-step time grows with the polynomial state on top
of that (2.4e-5 s at h=1, 1.6e-2 s at h=100).

| h | 1 | 5 | 10 | 25 | 50 | 100 |
|---|---|---|---|---|---|---|
| s/step | 2.39e-5 | 3.59e-5 | 2.00e-4 | 1.30e-3 | 4.02e-3 | 1.59e-2 |
| \|Q\| | 3 | 7 | 12 | 27 | 52 | 102 |

**Hop bound** k = 2…6 (`reachable_from_goal`): flat at ~2.5e-5 s/step, |Q| = 12
throughout — the hop bound prices path enumeration, and on these graphs the
frontier saturates within 2 hops.

**|L|** 10→100 agents: per-step time stays ~2.5e-5 s while enumerated paths grow
2→8 — cost tracks the ego's neighbourhood, not the global location count.

## MoonLight comparison (runs 1–10, bounded specs only)

MoonLight refuses the unbounded-horizon specs (`G`, unbounded `F`) outright —
they are automaton-only. On the specs both can monitor, per-step means:

| spec | automaton | MoonLight | ratio |
|---|---|---|---|
| reachable_from_goal | 2.26e-5 | 1.70e-3 | 75× |
| mutual_reach | 3.49e-5 | 1.53e-2 | 439× |
| escape_cluster_bounded | 3.72e-5 | 5.80e-5 | 1.6× |
| surround_bounded | 8.91e-5 | 2.07e-4 | 2.3× |

**Verdict agreement**: perfect except on the hop-interval reach specs
(`reachable_from_goal`, `mutual_reach`), where 9 of the (scenario, spec) cells
disagree on 1–2 egos. The third evaluator (shortest-path ground truth over the
graph, `bench.compare --spatial`) sides with the automaton in **95/95 (100%)**
comparisons, consistent with MoonLight treating the `d = 0` endpoint of
`reach[0,k]` differently (the boundary-semantics issue already flagged in the
paper margin).
