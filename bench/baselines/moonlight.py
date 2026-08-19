"""MoonLight as a second backend over the same scenarios.

MoonLight monitors a whole trace in one call and returns a piecewise-constant
verdict per location. This wraps that in the same :py:class:`RunRecord` the
automaton backend produces, so both land in one table.

The specification comes from :py:func:`strel_automata.moonlight.to_moonlight` and
the labels from ``Scenario.make_label_fn``, so neither the formula nor the atoms
can drift between the two backends.

The ``timeout_seconds`` guard here is wall-clock and is not comparable to the
automaton's path budget: the budget is a deterministic, machine-independent
count that is part of the cost being measured, while this only stops one
monitor call from hanging the suite. Never report the two as the same quantity.
"""

from __future__ import annotations

import math
import os
import threading
import time
from collections.abc import Callable, Hashable, Sequence
from typing import Any

import numpy as np
import numpy.typing as npt
from logic_asts.ltl import Always, Eventually, Next, Until, WeakUntil
from logic_asts.strel import STRELExpr

from bench.measure import RunRecord, peak_rss
from bench.scenarios import Scenario
from strel_automata.moonlight import signal_variables, to_moonlight
from strel_automata.spatial import Location

MARKER_SENTINEL = 1e6
"""Finite stand-in for an infinite label when handing a signal to MoonLight.

The lattice algebra gives a marker predicate the lattice bounds, which are
``+/-inf``. Our own monitor is fine with that, but MoonLight's min-max segment
arithmetic is not: an unbounded-distance ``escape`` over an all-``+inf`` signal
does not terminate, which is how ``escape_cluster`` came to exhaust a 300s guard
on every run while costing 0.14s under the Boolean algebra.

Any value that dominates every metric margin preserves the max-min result, since
a marker then still never decides a fold. Margins here are distances in an arena
of a few hundred units, so 1e6 is far above them and far below the range of a
double.
"""

__all__ = [
    "MARKER_SENTINEL",
    "MoonlightNoVerdict",
    "MoonlightResult",
    "MoonlightTimeout",
    "bounded_temporal_reach",
    "measure_moonlight",
    "scenario_to_inputs",
    "unmonitorable",
]


class MoonlightNoVerdict(Exception):
    """The trace is too short for MoonLight to conclude anything."""


class MoonlightTimeout(MoonlightNoVerdict):
    """A monitor call outran its wall-clock guard and was abandoned."""

    def __init__(self, timeout_seconds: float, ego: Location) -> None:
        super().__init__(
            f"moonlight: monitor call for ego {ego} exceeded "
            f"{timeout_seconds:g}s and was abandoned"
        )
        self.timeout_seconds: float = timeout_seconds
        self.ego: Location = ego


def bounded_temporal_reach[AP: Hashable](expr: STRELExpr[AP]) -> float:
    """The furthest into the future any *bounded* temporal operator looks.

    Not the same as ``expr.horizon()``: an unbounded operator anywhere makes the
    horizon infinite, which would mask a bounded operator nested inside it. It is
    the bounded ones that matter here, because each is a sliding window that has
    to fit in what remains of the trace.

    Nesting is summed along a path, since an outer window shifts an inner one.
    Distance intervals on the spatial operators are ignored: they constrain the
    graph, not the trace.
    """

    def walk(node: object) -> float:
        reach = 0.0
        match node:
            case Always(interval=interval) | Eventually(interval=interval):
                reach = _finite_end(interval)
            case Until(interval=interval) | WeakUntil(interval=interval):
                reach = _finite_end(interval)
            case Next(steps=steps):
                reach = float(steps or 1)
        children = getattr(node, "children", None)
        if callable(children):
            below = [walk(child) for child in children()]
            return reach + (max(below) if below else 0.0)
        return reach

    return walk(expr)


def _finite_end(interval: object) -> float:
    end = getattr(interval, "end", None)
    if end is None:
        return 0.0
    value = float(end)
    return 0.0 if math.isinf(value) else value


def unmonitorable[AP: Hashable](expr: STRELExpr[AP], steps: int) -> str | None:
    """Why MoonLight cannot monitor ``expr`` over ``steps`` samples, if it cannot.

    The constraint is a *bounded* temporal interval that outruns the trace, not an
    unbounded one. A bounded future operator is a sliding window over
    ``[t + a, t + b]``, so once ``b`` exceeds the remaining samples its result
    signal is empty, and either converting that to an array or feeding it to an
    enclosing operator throws a NullPointerException out of the JVM.

    An unbounded operator has its own implementation, which folds over whatever
    remains of the signal and shrinks nothing, so it is monitorable on any trace.
    ``strel_automata.moonlight`` emits it without an interval to reach that
    implementation: ``globally [0, inf]`` would take the sliding-window path with
    an upper bound past the end of the trace, and fail exactly as above.

    The test is on the bounded operators alone. ``expr.horizon()`` is infinite as
    soon as anything is unbounded, which would hide a bounded operator nested
    underneath -- and that nesting is precisely how the failure shows up, since
    the empty signal surfaces inside the enclosing unbounded operator.

    Whether MoonLight's finite-trace reading of an unbounded operator agrees with
    the automaton's weak/strong ``Next`` is a separate question, and the point of
    comparing them.
    """
    reach = bounded_temporal_reach(expr)
    if reach >= steps:
        return (
            f"a bounded temporal operator looks {reach:g} steps ahead,"
            f" more than the {steps} available"
        )
    return None


_loader_cache: Any = None


def _script_loader() -> Any:
    """Import MoonLight, starting a JVM the first time.

    ``JAVA_HOME`` has to point at a JDK *before* the import, so this is deferred
    rather than done at module scope.
    """
    global _loader_cache
    if _loader_cache is None:
        if "JAVA_HOME" not in os.environ:
            import jdk4py

            os.environ["JAVA_HOME"] = str(jdk4py.JAVA_HOME)
        import jnius_config

        if not jnius_config.vm_running:
            jnius_config.add_options("-Xmx4g")
        from moonlight import ScriptLoader

        _loader_cache = ScriptLoader
    return _loader_cache


def scenario_to_inputs(
    scenario: Scenario, ego: Location, variables: Sequence[str]
) -> tuple[list[float], list[list[list[float]]], list[float], list[list[list[float]]]]:
    """Build MoonLight's four arguments from a scenario.

    :param variables: the signal variables, in the order the script declares them.
        MoonLight matches them positionally and the wrong order does not raise.
    :returns: ``(graph_times, graph, signal_times, signal)``, the signal being
        location-major -- ``signal[agent][time][variable]``.
    """
    times = [float(t) for t in range(scenario.steps)]
    label_fn = scenario.make_label_fn(ego)

    graph: list[list[list[float]]] = []
    for model in scenario.graphs:
        edges = [
            [float(u), float(v), float(w)]
            for u, v, w in model.edges(data=scenario.dist_attr, default=1.0)
        ]
        # pyjnius infers the Java array type from the first element, so an empty
        # edge list raises IndexError. A positive-weight self-loop is never on a
        # shortest path, so adding one everywhere changes no verdict.
        edges += [[float(n), float(n), 1.0] for n in range(scenario.locations)]
        graph.append(edges)

    signal = [
        [
            [_finite(label_fn(scenario.graphs[t], loc, ap)) for ap in variables]
            for t in range(scenario.steps)
        ]
        for loc in range(scenario.locations)
    ]
    return times, graph, times, signal


class MoonlightResult:
    """The verdict signal for every location, plus what it cost."""

    def __init__(
        self,
        values: npt.NDArray[np.float64],
        valid_until: int,
        build_nanos: int,
        monitor_nanos: int,
        batched: bool,
    ) -> None:
        self.values: npt.NDArray[np.float64] = values
        """``(locations, steps)``, dense. Robustness under ``minmax``; +1/-1 under
        ``boolean``."""

        self.verdicts: npt.NDArray[np.bool_] = np.asarray(values > 0)
        """``(locations, steps)``, dense. The sign of :py:attr:`values`."""

        self.valid_until: int = valid_until
        """Last timestep whose verdict is meaningful.

        Past ``steps - 1 - horizon`` a bounded operator has run out of trace and
        MoonLight holds its last value, so those entries say nothing about the
        specification.
        """

        self.build_nanos: int = build_nanos
        self.monitor_nanos: int = monitor_nanos
        self.batched: bool = batched


def _finite(label: bool | float) -> float:
    """A label as a float MoonLight can work with, infinities clamped."""
    value = float(label)
    if math.isinf(value):
        return math.copysign(MARKER_SENTINEL, value)
    return value


def _densify(result: npt.NDArray[np.float64], steps: int) -> npt.NDArray[np.float64]:
    """Resample MoonLight's change points onto every timestep.

    The result holds only the points where a value changes, but every location
    shares one time grid that contains all of them, so this is exact.

    Returns the values themselves: under ``minmax`` they are the robustness, and
    under ``boolean`` they are +1.0 / -1.0, whose sign is the verdict. Do not take
    their truthiness -- ``bool(-1.0)`` is ``True``.
    """
    grid = result[0, :, 0]
    if not all(np.array_equal(grid, result[i, :, 0]) for i in range(result.shape[0])):
        raise ValueError(
            "moonlight: locations do not share one time grid; densify each separately"
        )
    index = np.searchsorted(grid, np.arange(steps, dtype=float), side="right") - 1
    return np.asarray(result[:, index, 1], dtype=np.float64)


def _run_with_deadline[T](fn: Callable[[], T], timeout: float) -> T:
    """Run ``fn`` on a daemon thread, giving up after ``timeout`` seconds.

    Giving up abandons the thread rather than stopping it; a JVM call is not
    interruptible from Python. The thread is a daemon so an abandoned call does
    not hold up interpreter exit, which a ``ThreadPoolExecutor`` worker would.

    :raises TimeoutError: if ``fn`` has not returned in time.
    """
    done: list[T] = []
    failed: list[BaseException] = []

    def target() -> None:
        try:
            done.append(fn())
        except BaseException as exc:  # noqa: BLE001
            # Deliberately blind: anything the JVM bridge raises has to cross back
            # to the calling thread, and swallowing it here would leave the caller
            # reading an empty `done`.
            failed.append(exc)

    thread = threading.Thread(target=target, daemon=True)
    thread.start()
    thread.join(timeout)
    if thread.is_alive():
        raise TimeoutError
    if failed:
        raise failed[0]
    return done[0]


def measure_moonlight[AP: Hashable](
    scenario: Scenario,
    spec_name: str,
    expr: STRELExpr[AP],
    *,
    egos: Sequence[Location] | None = None,
    timeout_seconds: float | None = None,
    quantitative: bool = False,
) -> tuple[list[RunRecord], MoonlightResult]:
    """Monitor ``expr`` over ``scenario`` and record what it cost.

    One call covers every location unless the labelling depends on the ego -- a
    marker predicate does -- in which case each ego needs its own call, and the
    cost difference between the two cases is itself a result.

    :param timeout_seconds: wall-clock guard on each monitor call, or ``None``
        for no guard. It is best-effort only: on expiry the JVM call is
        abandoned, not cancelled, so it keeps running and competing for CPU with
        whatever this process does next. Timings taken after a
        :py:class:`MoonlightTimeout` are therefore not trustworthy, and the
        caller should drop the rest of that scenario/spec instead of measuring
        on.
    :raises MoonlightTimeout: if a monitor call outruns ``timeout_seconds``.
    """
    if reason := unmonitorable(expr, scenario.steps):
        raise MoonlightNoVerdict(f"moonlight: {reason}")

    loader = _script_loader()
    variables = signal_variables(expr)
    chosen = list(scenario.egos if egos is None else egos)

    script = to_moonlight(
        expr,
        dist_attr=scenario.dist_attr,
        domain="minmax" if quantitative else "boolean",
    )
    build_start = time.perf_counter_ns()
    component = loader.loadFromText(script).getMonitor("phi").scriptComponent
    build_nanos = time.perf_counter_ns() - build_start

    def monitor(ego: Location) -> tuple[npt.NDArray[np.float64], int]:
        graph_times, graph, signal_times, signal = scenario_to_inputs(
            scenario, ego, variables
        )

        def call() -> Any:
            return component.monitorToDoubleArrayAdjacencyList(
                graph_times, graph, signal_times, signal
            )

        start = time.perf_counter_ns()
        if timeout_seconds is None:
            raw = np.array(call())
        else:
            try:
                raw = np.array(_run_with_deadline(call, timeout_seconds))
            except TimeoutError:
                raise MoonlightTimeout(timeout_seconds, ego) from None
        elapsed = time.perf_counter_ns() - start
        return _densify(raw, scenario.steps), elapsed

    batched = not _ego_dependent(scenario, variables, chosen)
    if batched:
        values, monitor_nanos = monitor(chosen[0])
        per_ego_nanos = monitor_nanos // max(len(chosen), 1)
    else:
        rows: list[npt.NDArray[np.float64]] = []
        monitor_nanos = 0
        for ego in chosen:
            dense, elapsed = monitor(ego)
            rows.append(dense[ego])
            monitor_nanos += elapsed
        values = np.zeros((scenario.locations, scenario.steps), dtype=np.float64)
        for ego, row in zip(chosen, rows, strict=True):
            values[ego] = row
        per_ego_nanos = monitor_nanos // max(len(chosen), 1)

    horizon = expr.horizon()
    valid_until = (
        scenario.steps - 1
        if not np.isfinite(horizon)
        else max(scenario.steps - 1 - int(horizon), 0)
    )

    formula_size = len(list(expr.iter_subtree()))
    complexity = scenario.complexity
    records = [
        RunRecord(
            backend="moonlight",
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
            # The automaton-side counters have no MoonLight counterpart; the
            # backend column is what distinguishes a zero here from a measurement.
            state_bound=0,
            states_declared=0,
            steps=scenario.steps,
            verdict=bool(values[ego, 0] > 0),
            robustness=float(values[ego, 0]) if quantitative else None,
            build_nanos=build_nanos,
            total_nanos=per_ego_nanos,
            mean_nanos=per_ego_nanos / max(scenario.steps, 1),
            p50_nanos=0.0,
            p95_nanos=0.0,
            p99_nanos=0.0,
            max_nanos=0,
            peak_nodes=0,
            final_nodes=0,
            peak_pending=0,
            reach_calls=0,
            escape_calls=0,
            paths=0,
            batched=batched,
            peak_rss_bytes=peak_rss(),
        )
        for ego in chosen
    ]
    return records, MoonlightResult(
        values, valid_until, build_nanos, monitor_nanos, batched
    )


def _ego_dependent(
    scenario: Scenario, variables: Sequence[str], egos: Sequence[Location]
) -> bool:
    """Whether the labelling changes with the ego.

    Decided by comparing two egos' signals rather than by looking for a predicate
    named like a marker, so a scenario is free to name its own.
    """
    if len(egos) < 2:
        return False
    first = scenario_to_inputs(scenario, egos[0], variables)[3]
    second = scenario_to_inputs(scenario, egos[1], variables)[3]
    return first != second
