"""Cross-checking the backends against each other and against ground truth.

Two comparisons:

* **Verdicts** -- for every ego both backends monitored, do they agree? Read from
  a ``runs.csv`` produced with ``--backend both``.
* **Spatial subformulas** -- a specification's instantaneous spatial parts are
  evaluated a third way, by shortest paths over the graph, and all three are
  compared per location and timestep. Where two monitors disagree this is what
  says which one is right.

    python -m bench.compare --out results/
    python -m bench.compare --out results/ --spatial
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import networkx as nx
import numpy as np
import numpy.typing as npt
from logic_asts.base import And, Not, Or, Variable
from logic_asts.base import Literal as BoolLiteral
from logic_asts.spec import Expr
from logic_asts.strel import Escape, Everywhere, Reach, Somewhere, STRELExpr

from bench.baselines.moonlight import MARKER_SENTINEL
from bench.measure import measure_run
from bench.run import build_main_suite, default_specs, parse_runs
from bench.scenarios import Scenario
from strel_automata.spatial import SpatialModel

__all__ = ["Agreement", "evaluate_spatial", "spatial_subformulas"]


class NotInstantaneous(Exception):
    """A subformula whose value at one timestep needs more than that timestep."""


@dataclass
class Agreement:
    """How two sources of verdicts compare."""

    scenario: str
    spec: str
    left: str
    right: str
    agree: int
    disagree: int
    disagreeing: list[int]

    @property
    def total(self) -> int:
        return self.agree + self.disagree


# --------------------------------------------------------------------------
# Ground truth for the instantaneous spatial fragment


def spatial_subformulas[AP: str](expr: STRELExpr[AP]) -> list[Expr]:
    """The spatial subformulas that depend on one timestep only.

    A spatial operator wrapping a temporal one cannot be checked a timestep at a
    time, so it is left out.
    """
    found: list[Expr] = []
    for node in expr.iter_subtree():
        if isinstance(node, Somewhere | Everywhere | Reach | Escape):
            try:
                _assert_instantaneous(node)
            except NotInstantaneous:
                continue
            found.append(node)
    return found


def _assert_instantaneous(expr: Expr) -> None:
    allowed = (
        BoolLiteral,
        Variable,
        Not,
        And,
        Or,
        Somewhere,
        Everywhere,
        Reach,
        Escape,
    )
    for node in expr.iter_subtree():
        if not isinstance(node, allowed):
            raise NotInstantaneous(
                f"compare: {type(node).__name__} needs more than one timestep"
            )


def evaluate_spatial(
    expr: Expr,
    graph: SpatialModel,
    labels: Mapping[str, npt.NDArray[np.bool_]],
    *,
    dist_attr: str,
) -> npt.NDArray[np.bool_]:
    """Evaluate an instantaneous formula at every location, by shortest paths.

    Independent of the automaton and of MoonLight: this walks the graph directly,
    so it is a third opinion rather than a restatement of either.

    :param labels: one Boolean vector per atomic predicate, indexed by location.
    :raises NotInstantaneous: for a temporal operator.
    """
    nodes = sorted(graph.nodes)
    size = len(nodes)

    def rec(node: Expr) -> npt.NDArray[np.bool_]:
        match node:
            case BoolLiteral(value=value):
                return np.full(size, bool(value))
            case Variable(name=name):
                return np.asarray(labels[str(name)], dtype=bool)
            case Not(arg=arg):
                return ~rec(arg)
            case And(args=args):
                out = rec(args[0])
                for a in args[1:]:
                    out = out & rec(a)
                return out
            case Or(args=args):
                out = rec(args[0])
                for a in args[1:]:
                    out = out | rec(a)
                return out
            case Somewhere(arg=arg, interval=interval, dist_fn=fn):
                return _reach(
                    np.full(size, True), rec(arg), graph, interval, fn or dist_attr
                )
            case Everywhere(arg=arg, interval=interval, dist_fn=fn):
                # everywhere phi = !somewhere !phi
                return ~_reach(
                    np.full(size, True), ~rec(arg), graph, interval, fn or dist_attr
                )
            case Reach(lhs=lhs, rhs=rhs, interval=interval, dist_fn=fn):
                return _reach(rec(lhs), rec(rhs), graph, interval, fn or dist_attr)
            case Escape(arg=arg, interval=interval, dist_fn=fn):
                return _escape(rec(arg), graph, interval, fn or dist_attr)
            case _:
                raise NotInstantaneous(
                    f"compare: no ground truth for {type(node).__name__}"
                )

    return rec(expr)


def _escape(
    arg: npt.NDArray[np.bool_],
    graph: SpatialModel,
    interval: object,
    attr: str,
) -> npt.NDArray[np.bool_]:
    """``escape[d1,d2] arg`` at every location.

    Holds when some path of ``arg`` locations leads from the source to a location
    whose *shortest-path* distance from the source lies in the interval. The
    interval constrains the endpoints only, not the route walked, so the distance is
    measured in the whole graph while the route is confined to ``arg``.

    Asking only whether such a location is reachable within the ``arg``-induced
    subgraph is enough: any walk collapses to a simple path over the same nodes.
    That is deliberately not how the automaton does it, which is the point of a
    reference implementation.
    """
    lower = float(getattr(interval, "start", None) or 0.0)
    end = getattr(interval, "end", None)
    upper = float("inf") if end is None else float(end)

    out = np.zeros(len(arg), dtype=bool)
    for source in range(len(arg)):
        if not arg[source]:
            continue
        lengths = cast(
            "Mapping[int, float]",
            nx.shortest_path_length(graph, source=source, weight=attr),
        )
        targets = {n for n, d in lengths.items() if lower <= float(d) <= upper}
        if not targets:
            continue

        # Flood the arg-induced subgraph outwards from the source.
        seen = {source}
        frontier = [source]
        while frontier and not (seen & targets):
            node = frontier.pop()
            for _, raw in graph.edges([node]):
                nxt = int(raw)
                if nxt not in seen and arg[nxt]:
                    seen.add(nxt)
                    frontier.append(nxt)
        out[source] = bool(seen & targets)
    return out


def _reach(
    lhs: npt.NDArray[np.bool_],
    rhs: npt.NDArray[np.bool_],
    graph: SpatialModel,
    interval: object,
    attr: str,
) -> npt.NDArray[np.bool_]:
    """``lhs reach[d1,d2] rhs`` at every location.

    A path counts when every location strictly before its end satisfies ``lhs``,
    its end satisfies ``rhs``, and its length lies in the interval.

    Enumerates simple paths by depth-first search rather than taking shortest
    distances. Shortest distances are not enough: with a positive lower bound the
    shortest route to a location can fall below the interval while a longer simple
    route lands inside it, and a distance-only reference would also count a walk
    that revisits a location. Both matter here, since a marker predicate holds only
    at the ego and reaching it again needs a cycle.
    """
    lower = float(getattr(interval, "start", None) or 0.0)
    end = getattr(interval, "end", None)
    upper = float("inf") if end is None else float(end)

    def walk(node: int, dist: float, visited: frozenset[int]) -> bool:
        for _, raw, weight in graph.edges([node], data=attr, default=1.0):
            nxt = int(raw)
            if nxt in visited:
                continue
            total = dist + float(weight)
            if total > upper:
                continue
            if rhs[nxt] and lower <= total <= upper:
                return True
            if lhs[nxt] and walk(nxt, total, visited | {nxt}):
                return True
        return False

    out = np.zeros(len(lhs), dtype=bool)
    for source in range(len(lhs)):
        # The zero-length path: the source itself, when the interval admits 0.
        if lower <= 0.0 <= upper and rhs[source]:
            out[source] = True
        elif lhs[source]:
            out[source] = walk(source, 0.0, frozenset({source}))
    return out


def _labels_at(
    scenario: Scenario, step: int, atoms: Sequence[str], ego: int
) -> dict[str, npt.NDArray[np.bool_]]:
    """Label every location at ``step``, as seen from ``ego``.

    The ego matters: a marker predicate holds only at the location being
    monitored, so ground truth has to be recomputed per ego rather than once.
    """
    label_fn = scenario.make_label_fn(ego)
    graph = scenario.graphs[step]
    return {
        ap: np.array(
            [bool(label_fn(graph, loc, ap)) for loc in range(scenario.locations)]
        )
        for ap in atoms
    }


# --------------------------------------------------------------------------
# Comparisons


def compare_verdicts(
    rows: Sequence[Mapping[str, str]], *, tolerance: float = 1e-6
) -> list[Agreement]:
    """Pair the backends' verdicts by ``(scenario, spec, ego)``.

    A run monitored in the lattice algebra reports a robustness, and the two
    backends are compared on that rather than on its sign, within ``tolerance``.
    Comparing the sign alone would pass whenever both agree on satisfaction while
    disagreeing about by how much, which is the part the weighted construction is
    responsible for.

    :param tolerance: absolute agreement window on a robustness. Floating-point
        association differs between a fold over paths and MoonLight's own order,
        so exact equality is not the right test.
    """

    def value(row: Mapping[str, str]) -> bool | float:
        raw = row.get("robustness", "")
        return float(raw) if raw not in ("", "None") else row["verdict"] == "True"

    def clamp(value: float) -> float:
        """An infinite label reaches MoonLight as a finite sentinel, so the two
        monitors report different numbers for the same saturated value."""
        if math.isinf(value):
            return math.copysign(MARKER_SENTINEL, value)
        return value

    def same(left: bool | float, right: bool | float) -> bool:
        if isinstance(left, bool) or isinstance(right, bool):
            return bool(left) == bool(right)
        return abs(clamp(left) - clamp(right)) <= tolerance

    verdicts: dict[tuple[str, str, str], dict[str, bool | float]] = {}
    for row in rows:
        # A refused run abandoned its fold partway, so its verdict is a bound
        # rather than a value. Comparing it would count enumeration cost as
        # disagreement.
        if row.get("outcome", "ok") != "ok":
            continue
        key = (row["scenario"], row["spec"], row["ego"])
        verdicts.setdefault(key, {})[row["backend"]] = value(row)

    grouped: dict[tuple[str, str], list[tuple[int, bool, bool]]] = {}
    for (scenario, spec, ego), by_backend in verdicts.items():
        if {"automaton", "moonlight"} <= by_backend.keys():
            agrees = same(by_backend["automaton"], by_backend["moonlight"])
            grouped.setdefault((scenario, spec), []).append((int(ego), agrees, True))

    return [
        Agreement(
            scenario=scenario,
            spec=spec,
            left="automaton",
            right="moonlight",
            agree=sum(a == m for _, a, m in entries),
            disagree=sum(a != m for _, a, m in entries),
            disagreeing=sorted(ego for ego, a, m in entries if a != m),
        )
        for (scenario, spec), entries in sorted(grouped.items())
    ]


def compare_spatial(
    scenario: Scenario,
    spec_name: str,
    expr: STRELExpr[str],
    *,
    steps: int | None = None,
) -> Iterator[Agreement]:
    """Check each instantaneous spatial subformula against shortest-path truth.

    Compares the automaton against ground truth over every location and timestep.
    A disagreement here is a defect, not a convention difference.
    """
    horizon = steps if steps is not None else scenario.steps
    for sub in spatial_subformulas(expr):
        atoms = sorted(
            {str(n.name) for n in sub.iter_subtree() if isinstance(n, Variable)}
        )
        mismatched: list[int] = []
        agree = disagree = 0
        for step in range(horizon):
            single = Scenario(
                name=scenario.name,
                graphs=[scenario.graphs[step]],
                locations=scenario.locations,
                make_label_fn=scenario.make_label_fn,
                egos=list(range(scenario.locations)),
                dist_attr=scenario.dist_attr,
                predicates=scenario.predicates,
            )
            for loc in range(scenario.locations):
                truth = evaluate_spatial(
                    sub,
                    scenario.graphs[step],
                    _labels_at(scenario, step, atoms, loc),
                    dist_attr=scenario.dist_attr,
                )
                got = bool(
                    measure_run(
                        single, spec_name, cast("STRELExpr[str]", sub), loc
                    ).record.verdict
                )
                if got == bool(truth[loc]):
                    agree += 1
                else:
                    disagree += 1
                    mismatched.append(loc)
        yield Agreement(
            scenario=scenario.name,
            spec=f"{spec_name} :: {sub}",
            left="automaton",
            right="shortest-path truth",
            agree=agree,
            disagree=disagree,
            disagreeing=sorted(set(mismatched)),
        )


def _report(title: str, agreements: Sequence[Agreement]) -> None:
    print(f"\n{title}")
    print("-" * len(title))
    if not agreements:
        print("  (nothing to compare)")
        return
    for item in agreements:
        rate = 100.0 * item.agree / item.total if item.total else 0.0
        print(
            f"  {item.scenario:<10} {item.spec:<52} "
            f"{item.left} vs {item.right}: {item.agree}/{item.total} ({rate:.1f}%)"
        )
        if item.disagreeing:
            shown = item.disagreeing[:12]
            more = "" if len(shown) == len(item.disagreeing) else " ..."
            print(f"      disagreeing: {shown}{more}")
    _summarise(agreements)


def _summarise(agreements: Sequence[Agreement]) -> None:
    """One line per comparison, since this is the number the paper quotes."""
    agree = sum(item.agree for item in agreements)
    total = sum(item.total for item in agreements)
    split = sum(1 for item in agreements if item.disagree)
    rate = 100.0 * agree / total if total else 0.0
    print(
        f"  overall: {agree}/{total} ({rate:.4f}%) over {len(agreements)}"
        f" comparisons, {split} of which disagree anywhere"
    )


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("results"))
    parser.add_argument("--trajectory-root", type=Path, default=Path("trajectory_data"))
    parser.add_argument("--run", type=int, default=1)
    parser.add_argument(
        "--runs",
        default=None,
        help="run selection like 1-100 or 1-5,20; overrides --run",
    )
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument(
        "--spatial", action="store_true", help="also check spatial subformulas"
    )
    parser.add_argument(
        "--spatial-steps", type=int, default=12, help="timesteps to check"
    )
    # build_main_suite reads this to pick the labelling; the ground truth itself is
    # Boolean, so the spatial check compares against Boolean labels either way.
    parser.add_argument(
        "--specs",
        default=None,
        help="comma-separated specification names, matching the bench.run stage",
    )
    parser.add_argument(
        "--algebra",
        choices=("boolean", "lattice"),
        default="boolean",
        help="which labelling the compared runs were monitored with",
    )
    args = parser.parse_args(argv)

    try:
        args.runs = parse_runs(args.runs) if args.runs else [args.run]
    except ValueError as err:
        parser.error(str(err))

    runs = args.out / "runs.csv"
    if runs.is_file():
        with runs.open() as handle:
            rows = list(csv.DictReader(handle))
        _report("Verdicts: automaton vs moonlight", compare_verdicts(rows))
    else:
        print(f"note: {runs} not found; skipping verdict comparison", file=sys.stderr)

    if args.spatial:
        suite = build_main_suite(args)
        agreements: list[Agreement] = []
        for scenario, _ in suite:
            for name, expr in default_specs(scenario.steps):
                if args.specs and name not in args.specs.split(","):
                    continue
                atoms = {
                    str(n.name) for n in expr.iter_subtree() if isinstance(n, Variable)
                }
                if not atoms <= scenario.predicates:
                    continue
                agreements.extend(
                    compare_spatial(scenario, name, expr, steps=args.spatial_steps)
                )
        _report("Spatial subformulas: automaton vs shortest-path truth", agreements)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
