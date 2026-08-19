"""Run the benchmark suite and write the results.

Usage::

    python -m bench.run --suite 2D --out results/
    python -m bench.run --suite horizon --out results/
"""

from __future__ import annotations

import argparse
import csv
import json
import platform
import sys
from collections.abc import Iterator, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import TYPE_CHECKING, Any

from logic_asts.base import Not, Variable
from logic_asts.strel import STRELExpr

from bench.measure import RunRecord, RunResult, StepRecord, measure_run
from bench.scenarios import (
    DegenerateTrace,
    Scenario,
    swarmlab_scenario,
    trajectory_scenario,
)
from strel_automata import (
    escape_cluster,
    establish_communication,
    mutual_reach,
    reach_avoid,
    reachable_from_goal,
    surround,
)
from strel_automata.data import Dimension

if TYPE_CHECKING:
    from bench.baselines.moonlight import MoonlightResult

TRAJECTORY_ROOT = Path("trajectory_data")

type SpecSet = list[tuple[str, STRELExpr[str]]]

TRAJECTORY_SUITES: dict[str, tuple[Dimension, ...]] = {
    "2D": ("2D",),
    "3D": ("3D",),
}


def default_specs(steps: int) -> SpecSet:
    """The specifications the trajectory data can label.

    All six are monitorable by both backends. MoonLight has a dedicated
    implementation for an unbounded temporal operator, reached by omitting the
    interval rather than writing ``[0, inf]``; its only real limit is a *bounded*
    interval that outruns the trace, which
    :py:func:`bench.baselines.moonlight.unmonitorable` still refuses.

    :param steps: the length of the trace these will be monitored against, kept
        for callers that size a specification against it.
    """
    del steps
    return [
        ("phi1_establish_communication", establish_communication()),
        ("phi2_reach_avoid", reach_avoid()),
        ("reachable_from_goal", reachable_from_goal(3)),
        ("mutual_reach", mutual_reach(3, 2)),
        ("escape_cluster", escape_cluster()),
        ("surround", surround()),
    ]


def parse_runs(spec: str) -> list[int]:
    """Expand a run selection like ``1``, ``1-100`` or ``1-5,20,40-42``."""
    runs: list[int] = []
    for piece in spec.split(","):
        piece = piece.strip()
        if not piece:
            continue
        if "-" in piece.lstrip("-"):
            lo, _, hi = piece.partition("-")
            start, end = int(lo), int(hi)
            if end < start:
                raise ValueError(f"run range {piece!r} ends before it starts")
            runs.extend(range(start, end + 1))
        else:
            runs.append(int(piece))
    if not runs:
        raise ValueError(f"no runs selected by {spec!r}")
    # Duplicates would double-weight a run in the aggregate.
    return sorted(dict.fromkeys(runs))


def _iter_specs(
    scenarios: Sequence[tuple[Scenario, SpecSet]],
    egos: int | None,
    wanted_scenarios: Sequence[str] | None = None,
    wanted: Sequence[str] | None = None,
) -> Iterator[tuple[Scenario, str, STRELExpr[str], list[int]]]:
    """Each specification a scenario can label, with the egos to monitor it at.

    Yields per specification rather than per ego, since MoonLight produces every
    ego's verdict in one call.
    """
    for scenario, specs in scenarios:
        if wanted_scenarios is not None and scenario.name not in wanted_scenarios:
            continue
        chosen = list(scenario.egos if egos is None else scenario.egos[:egos])
        for name, expr in specs:
            if wanted is not None and name not in wanted:
                continue
            atoms: Iterator[Variable[str] | Not[Any]] = expr.atomic_predicates(
                assume_nnf=False
            )
            needed: set[str] = {
                str(atom.name) for atom in atoms if isinstance(atom, Variable)
            }
            if missing := needed - scenario.predicates:
                print(
                    f"skip: {scenario.name} cannot label {sorted(missing)} for {name}",
                    file=sys.stderr,
                )
                continue
            yield scenario, name, expr, chosen


def build_trajectory_suite(
    args: argparse.Namespace, dimensions: Sequence[Dimension]
) -> list[tuple[Scenario, SpecSet]]:
    """Every specification against the chosen trajectory datasets, for every run.

    Each run is its own scenario, named for its index, so the aggregate over runs is
    taken downstream rather than being baked into a record.
    """
    suite: list[tuple[Scenario, SpecSet]] = []
    for index in args.runs:
        for dimension in dimensions:
            try:
                scenario = trajectory_scenario(
                    args.trajectory_root,
                    dimension,
                    index,
                    max_steps=args.max_steps,
                    quantitative=args.algebra == "lattice",
                    tag=args.scenario_tag,
                )
            except DegenerateTrace as err:
                # One unusable run must not take the other 99 with it.
                print(f"skip: {err}", file=sys.stderr)
                continue
            except FileNotFoundError as err:
                # A dataset may hold only one dimension, as the density sweep does.
                print(f"skip: {err}", file=sys.stderr)
                continue
            suite.append((scenario, default_specs(scenario.steps)))
    return suite


def build_swarmlab_suite(args: argparse.Namespace) -> list[tuple[Scenario, SpecSet]]:
    """Every specification against each converted SwarmLab map.

    One scenario per map rather than per seeded repetition, so ``--runs`` selects
    maps here. Only the two specifications the paper states for this domain are
    monitored; the rest are written against the synthetic datasets.
    """
    suite: list[tuple[Scenario, SpecSet]] = []
    root = Path(args.trajectory_root) / "swarmlab"
    for index in args.runs:
        try:
            scenario = swarmlab_scenario(
                root,
                index,
                max_steps=args.max_steps,
                quantitative=args.algebra == "lattice",
            )
        except FileNotFoundError as err:
            print(f"skip: {err}", file=sys.stderr)
            continue
        except DegenerateTrace as err:
            print(f"skip: {err}", file=sys.stderr)
            continue
        specs: SpecSet = [
            ("phi1_establish_communication", establish_communication()),
            ("phi2_reach_avoid", reach_avoid()),
        ]
        suite.append((scenario, specs))
    return suite


def build_horizon_suite(args: argparse.Namespace) -> list[tuple[Scenario, SpecSet]]:
    """Vary the bounded-interval horizon, holding the trace fixed.

    The trace is held fixed, so this uses the first selected run only; varying the
    run as well would confound the parameter being swept.
    """
    horizon_specs: SpecSet = [
        (f"establish_comms_horizon{h}", establish_communication(horizon=h))
        for h in (1, 5, 10, 25, 50, 100)
    ]

    base = trajectory_scenario(
        args.trajectory_root,
        "2D",
        args.runs[0],
        max_steps=args.max_steps,
        quantitative=args.algebra == "lattice",
    )
    return [(base, horizon_specs)]


def build_hop_location_suite(args: argparse.Namespace) -> list[tuple[Scenario, SpecSet]]:
    """Vary the hop bound and location count, holding the trace fixed.

    The trace is held fixed, so this uses the first selected run only; varying the
    run as well would confound the parameter being swept.
    """
    hop_specs: SpecSet = [
        (f"reachable_from_goal_hops{k}", reachable_from_goal(k))
        for k in (2, 3, 4, 5, 6)
    ]

    base = trajectory_scenario(
        args.trajectory_root,
        "2D",
        args.runs[0],
        max_steps=args.max_steps,
        quantitative=args.algebra == "lattice",
    )
    scenarios: list[tuple[Scenario, SpecSet]] = []

    # |L| sweep: restrict the 2D data to a prefix of its agents, which varies the
    # location count without touching the dynamics.
    for agents in (10, 25, 50, 100):
        trimmed = Scenario(
            name=f"2D_L{agents}",
            graphs=[g.subgraph(range(agents)).copy() for g in base.graphs],
            locations=agents,
            make_label_fn=base.make_label_fn,
            egos=list(range(min(agents, 5))),
            dist_attr=base.dist_attr,
            predicates=base.predicates,
        )
        scenarios.append((trimmed, hop_specs))
    return scenarios


def _write_verdicts(
    out: Path, scenario: str, spec: str, result: MoonlightResult
) -> None:
    """Keep MoonLight's per-location verdict signal as a regression artifact."""
    import numpy as np

    folder = out / "verdicts"
    folder.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        folder / f"{scenario}_{spec}.npz",
        verdicts=result.verdicts,
        valid_until=result.valid_until,
    )


def write_outputs(
    out: Path,
    records: list[RunRecord],
    steps: list[StepRecord],
    meta: dict[str, object],
) -> None:
    out.mkdir(parents=True, exist_ok=True)

    runs_csv = out / "runs.csv"
    with runs_csv.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(records[0].as_dict()))
        writer.writeheader()
        for record in records:
            writer.writerow(record.as_dict())

    if steps:
        with (out / "steps.csv").open("w", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(asdict(steps[0])))
            writer.writeheader()
            for step in steps:
                writer.writerow(asdict(step))

    summary = {
        "meta": meta,
        "runs": [record.as_dict() for record in records],
    }
    (out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(f"wrote {runs_csv} ({len(records)} runs)")


def summarise(records: list[RunRecord]) -> None:
    """Print the table the paper reports, grouped by scenario and specification."""
    header = (
        f"{'backend':<10} {'scenario':<12} {'spec':<30} {'|L|':>4} {'steps':>6} {'egos':>5} "
        f"{'|E|':>7} {'churn':>7} {'2-hop':>7} {'s/step':>10} {'p99 s':>10} "
        f"{'s/trace':>10} {'|Q|':>6} {'peak':>7} {'paths':>9} {'refused':>8}"
    )
    print("\n" + header)
    print("-" * len(header))

    groups: dict[tuple[str, str, str], list[RunRecord]] = {}
    for record in records:
        groups.setdefault((record.backend, record.scenario, record.spec), []).append(
            record
        )

    for (backend, scenario, spec), group in groups.items():
        n = len(group)
        per_step = sum(r.mean_nanos for r in group) / n * 1e-9
        p99 = max(r.p99_nanos for r in group) * 1e-9
        per_trace = sum(r.total_nanos for r in group) * 1e-9
        # Verdicts are not reported: they depend on untuned predicate bounds, and
        # the correctness claim comes from bench.compare's agreement checks instead.
        # What does belong here is how often enumeration refused to finish.
        refused = sum(r.outcome != "ok" for r in group)
        print(
            f"{backend:<10} {scenario:<12} {spec:<30} {group[0].locations:>4} {group[0].steps:>6} "
            f"{n:>5} {group[0].mean_edges:>7.1f} {group[0].edge_churn_rate:>7.1f} "
            f"{group[0].p95_two_hop_neighborhood:>7.1f} {per_step:>10.3e} "
            f"{p99:>10.3e} {per_trace:>10.3e} "
            f"{max(r.states_declared for r in group):>6} {max(r.peak_nodes for r in group):>7} "
            f"{sum(r.paths for r in group):>9} {refused:>6}/{n:<2}"
        )
    print(
        "\ns/trace is the sum over egos of that ego's summed step times; s/step is the"
        "\nmean over egos of that ego's mean step time. Both come from the same pass,"
        "\nso s/trace == s/step * steps * egos exactly."
        "\n|E| is the mean directed edge count over the trace; churn is the mean edge"
        "\ninsertions plus deletions per timestep; 2-hop is the p95 two-hop"
        "\nneighborhood size over all timestep/location pairs."
        "\nrefused counts egos whose enumeration exceeded the path budget."
        "\nFor correctness, run bench.compare: verdicts are left out here because they"
        "\nturn on untuned predicate bounds rather than on the monitor."
    )


def summarise_budget(records: list[RunRecord]) -> None:
    """Where enumeration refused to finish, and how much it had bought first.

    A refusal is a measurement rather than a failure: it is the reproducible point
    at which path enumeration stops being viable, so what matters is which
    specification refused, how far into the trace it got, and how many paths that
    cost. Printed only when something refused.
    """
    refused = [r for r in records if r.outcome != "ok"]
    if not refused:
        return

    budgets = sorted({r.path_budget for r in refused})
    allowance = f"{budgets[0]}" if len(budgets) == 1 else f"{budgets[0]}-{budgets[-1]}"
    title = f"Budget refusals ({allowance} paths per transition)"
    print(f"\n{title}")
    print("-" * len(title))

    header = (
        f"{'scenario':<12} {'spec':<30} {'refused':>9} "
        f"{'steps reached':>22} {'paths spent':>22}"
    )
    print(header)
    print(f"{'':<12} {'':<30} {'':>9} {'min/p50/max':>22} {'min/p50/max':>22}")

    attempted: dict[tuple[str, str], int] = {}
    for record in records:
        attempted[record.scenario, record.spec] = (
            attempted.get((record.scenario, record.spec), 0) + 1
        )

    groups: dict[tuple[str, str], list[RunRecord]] = {}
    for record in refused:
        groups.setdefault((record.scenario, record.spec), []).append(record)

    for (scenario, spec), group in sorted(groups.items()):
        steps = sorted(r.steps for r in group)
        paths = sorted(r.paths for r in group)

        def spread(values: list[int]) -> str:
            middle = values[len(values) // 2]
            return f"{values[0]}/{middle}/{values[-1]}"

        print(
            f"{scenario:<12} {spec:<30} "
            f"{len(group):>4}/{attempted[scenario, spec]:<4} "
            f"{spread(steps):>22} {spread(paths):>22}"
        )

    total = sum(len(g) for g in groups.values())
    print(
        f"\n{total} of {len(records)} runs refused, across {len(groups)}"
        f" (scenario, specification) pairs."
        "\nsteps reached counts the timesteps completed before the refusal, so a"
        "\nsmall number means the specification became unviable early in the trace."
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("results"))
    parser.add_argument(
        "--suite",
        choices=("2D", "3D", "swarmlab", "horizon", "hop-location"),
        default="2D",
    )
    parser.add_argument("--trajectory-root", type=Path, default=TRAJECTORY_ROOT)
    parser.add_argument(
        "--specs",
        default=None,
        help="comma-separated specification names to run; default is all of them."
        " Splitting an expensive specification into its own invocation is how the"
        " suite is parallelised, since one process runs its specifications in turn.",
    )
    parser.add_argument(
        "--scenarios",
        default=None,
        help="comma-separated scenario names to run; default is all scenarios in the suite.",
    )
    parser.add_argument(
        "--scenario-tag",
        default="",
        help="infix for scenario names, as in 2D_<tag>_run1. Needed when several"
        " shards share a dimension and run index but not a dataset, so that a"
        " merge over them keeps the two apart.",
    )
    parser.add_argument(
        "--algebra",
        choices=("boolean", "lattice"),
        default="boolean",
        help="monitor Boolean verdicts, or max-min robustness over the reals",
    )
    parser.add_argument("--run", type=int, default=1, help="trajectory run index")
    parser.add_argument(
        "--runs",
        default=None,
        help="run selection like 1-100 or 1-5,20; overrides --run",
    )
    parser.add_argument(
        "--max-steps",
        type=int,
        default=None,
        help="truncate every trace to this many steps (default: the whole trace)",
    )
    parser.add_argument(
        "--path-budget",
        type=int,
        default=0,
        help="paths one transition may enumerate; 0 for unlimited",
    )
    parser.add_argument(
        "--moonlight-timeout",
        type=float,
        default=None,
        help="wall-clock seconds per MoonLight call; a liveness guard only, not"
        " comparable to --path-budget",
    )
    parser.add_argument("--egos", type=int, default=5, help="egos per scenario")
    parser.add_argument("--all-egos", action="store_true")
    parser.add_argument(
        "--backend", choices=("automaton", "moonlight", "both"), default="automaton"
    )
    parser.add_argument("--emit-steps", action="store_true", help="per-step CSV too")
    args = parser.parse_args(argv)

    try:
        args.runs = parse_runs(args.runs) if args.runs else [args.run]
    except ValueError as err:
        parser.error(str(err))

    builders = {
        "2D": lambda parsed: build_trajectory_suite(parsed, TRAJECTORY_SUITES["2D"]),
        "3D": lambda parsed: build_trajectory_suite(parsed, TRAJECTORY_SUITES["3D"]),
        "horizon": build_horizon_suite,
        "hop-location": build_hop_location_suite,
        "swarmlab": build_swarmlab_suite,
    }
    if args.specs is not None:
        args.specs = [name.strip() for name in args.specs.split(",") if name.strip()]
    if args.scenarios is not None:
        args.scenarios = [
            name.strip() for name in args.scenarios.split(",") if name.strip()
        ]
    builder = builders[args.suite]
    scenarios = builder(args)
    if args.specs is not None:
        known = {name for _, specs in scenarios for name, _ in specs}
        if unknown := set(args.specs) - known:
            parser.error(
                f"unknown specification(s) {sorted(unknown)}; known: {sorted(known)}"
            )
    if args.scenarios is not None:
        known_scenarios = {scenario.name for scenario, _ in scenarios}
        if unknown := set(args.scenarios) - known_scenarios:
            parser.error(
                f"unknown scenario(s) {sorted(unknown)}; known: {sorted(known_scenarios)}"
            )
    egos = None if args.all_egos else args.egos
    budget = args.path_budget or None

    backends = ("automaton", "moonlight") if args.backend == "both" else (args.backend,)
    records: list[RunRecord] = []
    steps: list[StepRecord] = []
    # A MoonLight timeout abandons a JVM call that keeps running, so every later
    # timing in this process is suspect. Stop measuring that scenario rather than
    # report numbers taken against a competing thread.
    poisoned: set[str] = set()
    for scenario, name, expr, chosen in _iter_specs(
        scenarios, egos, args.scenarios, args.specs
    ):
        if "automaton" in backends:
            aborted = 0
            for ego in chosen:
                result: RunResult = measure_run(
                    scenario,
                    name,
                    expr,
                    ego,
                    collect_steps=args.emit_steps,
                    path_budget=budget,
                    quantitative=args.algebra == "lattice",
                )
                aborted += result.record.outcome != "ok"
                records.append(result.record)
                steps.extend(result.steps)
            note = f"  {aborted}/{len(chosen)} over budget" if aborted else ""
            print(
                f"  automaton {scenario.name:<10} {name:<32} "
                f"{records[-1].seconds_per_step:.3e} s/step  "
                f"|Q|={records[-1].states_declared}{note}",
                flush=True,
            )
        if "moonlight" in backends:
            from bench.baselines.moonlight import (
                MoonlightNoVerdict,
                MoonlightTimeout,
                measure_moonlight,
            )

            if scenario.name in poisoned:
                print(
                    f"skip: {scenario.name} {name}: after an earlier timeout",
                    file=sys.stderr,
                )
                continue
            try:
                ml_records, ml = measure_moonlight(
                    scenario,
                    name,
                    expr,
                    egos=chosen,
                    timeout_seconds=args.moonlight_timeout,
                    quantitative=args.algebra == "lattice",
                )
            except MoonlightTimeout as err:
                poisoned.add(scenario.name)
                print(f"timeout: {scenario.name} {name}: {err}", file=sys.stderr)
                continue
            except MoonlightNoVerdict as err:
                print(f"skip: {scenario.name} {name}: {err}", file=sys.stderr)
                continue
            records.extend(ml_records)
            _write_verdicts(args.out, scenario.name, name, ml)
            print(
                f"  moonlight {scenario.name:<10} {name:<32} "
                f"{ml.monitor_nanos / 1e9:.3f} s total  "
                f"batched={ml.batched}  valid<={ml.valid_until}",
                flush=True,
            )

    if not records:
        print("no runs produced", file=sys.stderr)
        return 1

    meta: dict[str, object] = {
        "suite": args.suite,
        "algebra": args.algebra,
        "backend": args.backend,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "processor": platform.processor(),
        "max_steps": args.max_steps,
        "egos": egos,
        "runs": args.runs,
        "path_budget": args.path_budget,
        "moonlight_timeout": args.moonlight_timeout,
        "scenarios": args.scenarios,
    }
    write_outputs(args.out, records, steps, meta)
    summarise(records)
    summarise_budget(records)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
