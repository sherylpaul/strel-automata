"""Instrumented monitoring runs.

Every figure reported here comes from a single pass over the trace, timed step by
step. The total for a trace is the sum of its step times by construction, so the
per-trace and per-step figures cannot disagree.

Spatial work is counted by the automaton itself, which charges every enumerated path
against the same budget that can refuse one. Counting used to wrap
``bounded_simple_paths``, which ``expand_escape`` does not go through, so escape
paths went uncounted.
"""

from __future__ import annotations

import resource
import statistics
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field
from time import perf_counter_ns
from typing import Any

from logic_asts.strel import STRELExpr
from pollywog import MaxMinExtendedReal

from bench.scenarios import Scenario
from strel_automata.algebra import Algebra, BooleanAlgebra, LatticeAlgebra
from strel_automata.automaton import StrelAutomaton
from strel_automata.monitor import Monitor
from strel_automata.spatial import Location, PathBudgetExceeded, State

__all__ = ["RunRecord", "StepRecord", "measure_run", "peak_rss"]


def peak_rss() -> int:
    """Peak resident set size of this process, in bytes."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024


@dataclass
class StepRecord:
    """One monitored timestep."""

    scenario: str
    spec: str
    ego: int
    step: int
    nanos: int
    nodes: int
    pending: int
    paths: int


@dataclass
class RunRecord:
    """One trace monitored at one ego location."""

    backend: str
    scenario: str
    spec: str
    ego: int
    ego_name: str
    locations: int
    mean_edges: float
    p95_edges: float
    edge_churn_rate: float
    mean_out_degree: float
    p95_two_hop_neighborhood: float
    formula_size: int
    state_bound: int
    states_declared: int
    steps: int
    verdict: bool
    build_nanos: int
    total_nanos: int
    mean_nanos: float
    p50_nanos: float
    p95_nanos: float
    p99_nanos: float
    max_nanos: int
    peak_nodes: int
    final_nodes: int
    peak_pending: int
    reach_calls: int
    escape_calls: int
    paths: int
    robustness: float | None = None
    """The quantitative value under a lattice algebra, or ``None`` under a Boolean
    one. ``verdict`` is its sign, so the two agree on satisfaction."""

    batched: bool = False
    """Whether one call produced every ego's verdict, making the per-ego times a
    share of a batch rather than separate measurements."""

    peak_rss_bytes: int = 0
    """Process-wide high-water mark, so it includes anything measured earlier in
    the same process -- notably a JVM once one has been started."""

    outcome: str = "ok"
    """``ok`` if the run produced a verdict, ``budget_exceeded`` if a transition ran
    out of its path allowance. On ``budget_exceeded`` the verdict is meaningless and
    the timings cover only the steps completed before the refusal; ``steps`` says how
    many those were and ``paths`` how much enumeration they bought."""

    path_budget: int = 0
    """The per-transition allowance in force, or ``0`` for unlimited."""

    @property
    def seconds_per_step(self) -> float:
        return self.mean_nanos * 1e-9

    @property
    def seconds_per_trace(self) -> float:
        return self.total_nanos * 1e-9

    def as_dict(self) -> dict[str, object]:
        data = asdict(self)
        data["seconds_per_step"] = self.seconds_per_step
        data["seconds_per_trace"] = self.seconds_per_trace
        return data


@dataclass
class RunResult:
    record: RunRecord
    steps: list[StepRecord] = field(default_factory=list)


def _percentile(values: Sequence[int], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(int(fraction * (len(ordered) - 1)), len(ordered) - 1)
    return float(ordered[index])


def make_algebra(quantitative: bool) -> Algebra[State, Any]:
    """The algebra a run is monitored in.

    The lattice is max-min over the extended reals, so a robustness carries the
    scenario's own units and its sign is the Boolean verdict.
    """
    if quantitative:
        return LatticeAlgebra[State](MaxMinExtendedReal)
    return BooleanAlgebra[State]()


def measure_run(
    scenario: Scenario,
    spec_name: str,
    expr: STRELExpr[str],
    ego: Location,
    *,
    collect_steps: bool = False,
    path_budget: int | None = None,
    quantitative: bool = False,
) -> RunResult:
    """Monitor ``scenario`` at ``ego`` and record what it cost.

    A run that exceeds its path budget still returns a record: the steps completed
    before the refusal are the measurement, and ``outcome`` marks the verdict absent.

    :param collect_steps: keep a record per timestep as well as the summary. Traces
        here run to thousands of steps, so this is off by default.
    :param path_budget: paths one transition may enumerate; unlimited by default.
    :param quantitative: monitor in the lattice algebra rather than the Boolean
        one, so the run reports a robustness as well as a verdict.
    """
    algebra = make_algebra(quantitative)
    label_fn = scenario.make_label_fn(ego)

    build_start = perf_counter_ns()
    machine = StrelAutomaton(
        expr,
        algebra,
        label_fn=label_fn,
        locations=scenario.locations,
        dist_attr=scenario.dist_attr,
        ego=ego,
        path_budget=path_budget,
    )
    monitor = Monitor(machine)
    build_nanos = perf_counter_ns() - build_start

    formula_size = len(list(machine.expr.iter_subtree()))
    timings: list[int] = []
    steps: list[StepRecord] = []
    peak_nodes = peak_pending = 0

    stats = machine.stats
    outcome = "ok"
    verdict = False
    robustness: float | None = None
    for index, graph in enumerate(scenario.graphs):
        before = stats.paths
        start = perf_counter_ns()
        try:
            monitor.step(graph)
        except PathBudgetExceeded:
            # The step is abandoned, so it is not timed: a partial step would drag
            # the percentiles towards a duration that bought no transition.
            outcome = "budget_exceeded"
            break
        elapsed = perf_counter_ns() - start

        timings.append(elapsed)
        nodes = monitor.state.node_count()
        pending = len(monitor.pending)
        peak_nodes = max(peak_nodes, nodes)
        peak_pending = max(peak_pending, pending)
        if collect_steps:
            steps.append(
                StepRecord(
                    scenario=scenario.name,
                    spec=spec_name,
                    ego=ego,
                    step=index,
                    nanos=elapsed,
                    nodes=nodes,
                    pending=pending,
                    paths=stats.paths - before,
                )
            )
    if outcome == "ok":
        value = monitor.verdict()
        robustness = None if isinstance(value, bool) else float(value)
        # Under max-min a positive value means satisfied, so the two agree.
        verdict = value if isinstance(value, bool) else float(value) > 0.0

    complexity = scenario.complexity
    record = RunRecord(
        backend="automaton",
        scenario=scenario.name,
        spec=spec_name,
        ego=ego,
        ego_name=scenario.name_of(ego),
        locations=scenario.locations,
        mean_edges=complexity.mean_edges,
        p95_edges=complexity.p95_edges,
        edge_churn_rate=complexity.edge_churn_rate,
        mean_out_degree=complexity.mean_out_degree,
        p95_two_hop_neighborhood=complexity.p95_two_hop_neighborhood,
        formula_size=formula_size,
        state_bound=2 * scenario.locations * formula_size,
        states_declared=len(algebra.context),
        steps=len(timings),
        verdict=verdict,
        robustness=robustness,
        build_nanos=build_nanos,
        total_nanos=sum(timings),
        mean_nanos=statistics.fmean(timings) if timings else 0.0,
        p50_nanos=_percentile(timings, 0.50),
        p95_nanos=_percentile(timings, 0.95),
        p99_nanos=_percentile(timings, 0.99),
        max_nanos=max(timings, default=0),
        peak_nodes=peak_nodes,
        final_nodes=monitor.state.node_count(),
        peak_pending=peak_pending,
        reach_calls=stats.reach_calls,
        escape_calls=stats.escape_calls,
        paths=stats.paths,
        peak_rss_bytes=peak_rss(),
        outcome=outcome,
        path_budget=path_budget or 0,
    )
    return RunResult(record=record, steps=steps)
