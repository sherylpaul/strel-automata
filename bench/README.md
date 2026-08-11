# Benchmarks

```shell
python -m bench.run --out results/                  # every spec, both datasets
python -m bench.run --backend both --out results/   # add the MoonLight baseline
python -m bench.compare --out results/ --spatial    # agreement and ground truth
python -m bench.run --suite sweep --out results/    # one parameter at a time
python -m bench.run --all-egos --emit-steps         # every ego, per-step rows
```

Writes `runs.csv` (one row per scenario x spec x ego), `summary.json`
(those rows plus machine metadata),
and with `--emit-steps` a `steps.csv` of one row per timestep.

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
| `states_declared` / `state_bound` | states reached, against `2|L||phi|` |
| `peak_nodes`, `final_nodes`, `peak_pending` | diagram size and outstanding obligations |
| `reach_calls`, `escape_calls`, `paths` | spatial expansions, and paths enumerated |

## Scenarios

`trajectory_data/{2D,3D}`: 100 agents in 2D, 8 in 3D, 51 timesteps.
The directed sensing graph is reversed,
so a spatial operator walking out from the ego follows its incoming edges.
`goal` is within 20 of the origin, `label_agent` marks the ego,
every agent is a `drone`, and the first two are also a `groundstation`.

A spec is skipped when a scenario cannot label one of its atomic predicates,
and the run reports which -- `phi2_reach_avoid` needs `obstacle`,
which nothing here labels.

`Scenario.check_dynamic` raises `DegenerateTrace`
if the graph is identical at every timestep;
`trajectory_scenario` calls it on construction.

## Baselines

`--backend {automaton,moonlight,both}` picks the monitor; rows carry a
`backend` column. `bench/compare.py` reports where the two disagree and checks
each against an independent enumeration of simple paths. See
`bench/baselines/README.md`.

## Sweeps

`--suite sweep` varies the bounded-interval horizon of `establish_communication`,
the hop bound of `reachable_from_goal`,
and `|L|` by restricting the 2D data to a prefix of its agents.
Intervals are non-degenerate,
so `horizon=0` and `hops=1` are rejected by the spec builders.
