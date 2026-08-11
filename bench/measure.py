"""Instrumented monitoring runs.

Every figure reported here comes from a single pass over the trace, timed step by
step. The total for a trace is the sum of its step times by construction, so the
per-trace and per-step figures cannot disagree.

Spatial work is counted by wrapping the path enumeration for the duration of a run.
The wrappers are installed and removed around each run rather than left in place,
so an unmeasured monitor pays nothing.
"""

from __future__ import annotations

import contextlib
import resource
import statistics
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass, field
from time import perf_counter_ns

from logic_asts.strel import STRELExpr

import strel_automata.automaton as automaton_module
import strel_automata.spatial as spatial_module
from bench.scenarios import Scenario
from strel_automata.algebra import BooleanAlgebra
from strel_automata.automaton import StrelAutomaton
from strel_automata.monitor import Monitor
from strel_automata.spatial import Location, State

__all__ = ["RunRecord", "StepRecord", "measure_run", "peak_rss", "spatial_counters"]


def peak_rss() -> int:
    """Peak resident set size of this process, in bytes."""
    return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024


@dataclass
class Counters:
    """Spatial work done since the counters were installed."""

    reach_calls: int = 0
    escape_calls: int = 0
    paths: int = 0

    def reset(self) -> None:
        self.reach_calls = self.escape_calls = self.paths = 0


@contextlib.contextmanager
def spatial_counters() -> Iterator[Counters]:
    """Count spatial expansions and enumerated paths for the duration of the block."""
    counters = Counters()
    real_paths = spatial_module.bounded_simple_paths
    real_reach = automaton_module.expand_reach
    real_escape = automaton_module.expand_escape

    def counted_paths(*args, **kwargs):  # pyright: ignore[reportMissingParameterType]
        for path in real_paths(*args, **kwargs):
            counters.paths += 1
            yield path

    def counted_reach(*args, **kwargs):  # pyright: ignore[reportMissingParameterType]
        counters.reach_calls += 1
        return real_reach(*args, **kwargs)

    def counted_escape(*args, **kwargs):  # pyright: ignore[reportMissingParameterType]
        counters.escape_calls += 1
        return real_escape(*args, **kwargs)

    # `expand_reach` resolves `bounded_simple_paths` as a module global at call
    # time, so patching the module reaches inside it.
    spatial_module.bounded_simple_paths = counted_paths  # pyright: ignore[reportAttributeAccessIssue]
    automaton_module.expand_reach = counted_reach  # pyright: ignore[reportAttributeAccessIssue]
    automaton_module.expand_escape = counted_escape  # pyright: ignore[reportAttributeAccessIssue]
    try:
        yield counters
    finally:
        spatial_module.bounded_simple_paths = real_paths  # pyright: ignore[reportAttributeAccessIssue]
        automaton_module.expand_reach = real_reach  # pyright: ignore[reportAttributeAccessIssue]
        automaton_module.expand_escape = real_escape  # pyright: ignore[reportAttributeAccessIssue]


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
    batched: bool = False
    """Whether one call produced every ego's verdict, making the per-ego times a
    share of a batch rather than separate measurements."""

    peak_rss_bytes: int = 0
    """Process-wide high-water mark, so it includes anything measured earlier in
    the same process -- notably a JVM once one has been started."""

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


def measure_run(
    scenario: Scenario,
    spec_name: str,
    expr: STRELExpr[str],
    ego: Location,
    *,
    collect_steps: bool = False,
) -> RunResult:
    """Monitor ``scenario`` at ``ego`` and record what it cost.

    :param collect_steps: keep a record per timestep as well as the summary. Traces
        here run to thousands of steps, so this is off by default.
    """
    algebra = BooleanAlgebra[State]()
    label_fn = scenario.make_label_fn(ego)

    build_start = perf_counter_ns()
    machine = StrelAutomaton(
        expr,
        algebra,
        label_fn=label_fn,
        locations=scenario.locations,
        dist_attr=scenario.dist_attr,
        ego=ego,
    )
    monitor = Monitor(machine)
    build_nanos = perf_counter_ns() - build_start

    formula_size = len(list(machine.expr.iter_subtree()))
    timings: list[int] = []
    steps: list[StepRecord] = []
    peak_nodes = peak_pending = 0

    with spatial_counters() as counters:
        for index, graph in enumerate(scenario.graphs):
            before = counters.paths
            start = perf_counter_ns()
            monitor.step(graph)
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
                        paths=counters.paths - before,
                    )
                )
        verdict = bool(monitor.verdict())
        totals = Counters(counters.reach_calls, counters.escape_calls, counters.paths)

    record = RunRecord(
        backend="automaton",
        scenario=scenario.name,
        spec=spec_name,
        ego=ego,
        ego_name=scenario.name_of(ego),
        locations=scenario.locations,
        formula_size=formula_size,
        state_bound=2 * scenario.locations * formula_size,
        states_declared=len(algebra.context),
        steps=len(timings),
        verdict=verdict,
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
        reach_calls=totals.reach_calls,
        escape_calls=totals.escape_calls,
        paths=totals.paths,
        peak_rss_bytes=peak_rss(),
    )
    return RunResult(record=record, steps=steps)
