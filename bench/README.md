# Benchmarks

```shell
python -m bench.run --suite 2D --out results/       # every spec, 2D synthetic
python -m bench.run --suite 3D --out results/       # every spec, 3D synthetic
python -m bench.run --suite 2D --backend both --out results/   # add MoonLight
python -m bench.compare --out results/              # backend agreement
python -m bench.run --suite horizon --out results/  # temporal complexity
python -m bench.run --suite hop-location --out results/   # spatial complexity
python -m bench.run --all-egos --emit-steps         # every ego, per-step rows
python -m bench.run --suite 2D --runs 1-100 --out results/  # every run, 2D
python -m bench.run --path-budget 200000            # refuse a runaway expansion
```

Writes `runs.csv` (one row per scenario x spec x ego x backend), `summary.json`
(those rows plus machine metadata and the flags in force),
and with `--emit-steps` a `steps.csv` of one row per timestep.

## Flags that change what is measured

| Flag | Effect |
| --- | --- |
| `--runs 1-100` | one scenario per run, named for its index; aggregate downstream. `--run` still takes a single index |
| `--path-budget N` | paths one *transition* may enumerate before refusing. `0` is unlimited |
| `--moonlight-timeout S` | wall-clock guard on the JVM call. A liveness guard only -- see the caveats below |
| `--max-steps`, `--egos`, `--all-egos` | trim the trace, or the egos monitored |

A run that exceeds its path budget still produces a row: the steps completed
before the refusal are the measurement, and `outcome` marks the verdict absent.
The refusal is deterministic and machine-independent, so it reproduces.

## Method

One pass over the trace, timed per step with `perf_counter_ns`.
A trace's total is the sum of its step times,
so `seconds_per_trace == seconds_per_step * steps` exactly.
Across egos, `s/step` is the mean of each ego's mean
and `s/trace` the sum of each ego's total.

No best-of-N: `p50`/`p95`/`p99`/`max` are recorded instead.

## Columns

| Column | Meaning |
| --- | --- |
| `mean/p50/p95/p99/max_nanos` | per-step latency |
| `total_nanos` | whole trace, equal to the sum of its steps |
| `build_nanos` | rewriting the spec and building the automaton, once |
| `mean_edges`, `p95_edges`, `edge_churn_rate`, `mean_out_degree`, `p95_two_hop_neighborhood` | scenario-derived graph and neighborhood complexity, identical across backends for the same trace |
| `states_declared` / `state_bound` | states reached, against `2|L||phi|` |
| `peak_nodes`, `final_nodes`, `peak_pending` | diagram size and outstanding obligations |
| `reach_calls`, `escape_calls`, `paths` | spatial expansions, and paths enumerated |
| `outcome` | `ok`, or `budget_exceeded` when a transition ran out of its allowance |
| `path_budget` | the allowance in force, `0` for unlimited |
| `verdict` | meaningless unless `outcome == "ok"` |
| `batched` | one call produced every ego's verdict, so per-ego times are a share of a batch rather than separate measurements |
| `peak_rss_bytes` | process-wide, so it includes anything measured earlier in the same process -- notably a JVM once one has started |

## Scenarios

`trajectory_data/{2D,3D}`: 100 agents in 2D, 8 in 3D, 51 timesteps.
The directed sensing graph is reversed,
so a spatial operator walking out from the ego follows its incoming edges.
`goal` is within 20 of the origin, `label_agent` marks the ego,
every agent is a `drone`, the first two are also a `groundstation`,
and `obstacle` is a disc at `(35, 0)` of radius 10.

`obstacle` is a labelling overlay, not part of the data:
the trajectories were generated without it, so agents walk straight through.
It is fine for measuring cost and overclaims if read as a model.

A spec is skipped when a scenario cannot label one of its atomic predicates,
and the run reports which.

`Scenario.check_dynamic` raises `DegenerateTrace` when no timestep differs
observably from the one before -- comparing directed edges *and* the locations
satisfying each predicate, so a permanently empty graph with moving labels is
still dynamic. `trajectory_scenario` calls it on construction, and the suite
builders skip a run that raises rather than aborting the suite.

## What goes in the paper

Which column answers which claim.

| Claim | Columns |
| --- | --- |
| Monitoring is fast enough to be online | `p50/p95/p99/max_nanos`, against the sampling period |
| Cost per trace is consistent with cost per step | `total_nanos`, `mean_nanos`, `steps` |
| Scenario hardness is visible in the trace itself | `mean_edges`, `p95_edges`, `edge_churn_rate`, `mean_out_degree`, `p95_two_hop_neighborhood` |
| Symbolic memory tracks the specification, not the trace | `peak_nodes`, `final_nodes`, `peak_pending` over `steps` |
| The size bound holds | `states_declared` against `state_bound` |
| Transition cost escapes that bound | `paths`, `reach_calls`, `escape_calls` |
| Here is where it stops working | `outcome == "budget_exceeded"`, with `paths` at refusal |
| Against the baseline | the `backend` column, on the specs MoonLight accepts |

Four things to state rather than let a reader infer:

- **The two timing columns reconcile by construction.**
  `total_nanos` is the sum of the step times of the same pass, so
  `seconds_per_trace == seconds_per_step * steps` exactly.
  Say so -- an earlier version of the results table had columns that did not
  reconcile, and that is the first thing a reviewer checks.
- **No best-of-N.** Percentiles come from every step of one pass. If a previous
  table reported a mean of the best trials, the numbers are not comparable.
- **MoonLight cannot monitor an unbounded horizon at all.** Being offline it has
  no end-of-trace convention. This affects `phi1_establish_communication`,
  `escape_cluster` and `surround`; the `*_bounded` variants exist so the same
  property can be compared on both monitors. Report the coverage explicitly
  rather than leaving the gaps looking like an omission.
- **A bounded interval is not free.** It unrolls into one state per step, so
  `|Q|` rises from 1 to `steps + 1`. That is the price of the comparable form
  and belongs in the table next to the timing.

Do not report:

- Any MoonLight timing taken after a `--moonlight-timeout` fired. The abandoned
  JVM call keeps running and competing for CPU; the runner drops the rest of
  that scenario for this reason.
- Per-ego MoonLight times as independent measurements when `batched` is true.
  They are one call's time divided by the ego count.
- `peak_rss_bytes` as the monitor's memory when the baseline ran first in the
  same process. It is a process-wide high-water mark and includes the JVM.
- `state_bound` as a "before pruning" automaton size. It is the static
  syntactic bound `2|L||phi|`, not a constructed pre-pruning machine.
- `verdict` when `outcome != "ok"`.

Satisfaction counts are context, not a result. A specification that nothing
satisfies still enumerates paths, which is the quantity being measured -- but a
table where every spec reports 0/N invites the question anyway, so tune the
bounds or say why they are where they are.

## Baselines

`--backend {automaton,moonlight,both}` picks the monitor; rows carry a
`backend` column. `bench/compare.py` reports where the two disagree. See
`bench/baselines/README.md` for the MoonLight setup and
`docs/specifications.rst` for the semantics caveats behind the comparison.

## Complexity Suites

`--suite horizon` varies the bounded-interval horizon of
`establish_communication`.
`--suite hop-location` varies the hop bound of `reachable_from_goal`
and `|L|` by restricting the 2D data to a prefix of its agents.
Intervals are non-degenerate, so `horizon=0` and `hops=1`
are rejected by the spec builders.

These suites hold the trace fixed and use the first selected run only,
since varying the run would confound the parameter being swept.
`|L|` is capped at the agent count of the dataset;
`bench/generate.py` takes `--agents` and `--sensing-threshold`
to make a denser or larger one.
