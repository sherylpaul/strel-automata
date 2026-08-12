"""Localise where MoonLight and the automaton disagree on ``somewhere``.

Every specification that disagrees uses ``somewhere`` with a strictly positive
lower distance bound; every one that agrees uses ``reach`` with a lower bound of
zero. ``rem:simple-paths`` says a positive lower bound is exactly what
distinguishes simple paths from routes, so it names the right place -- but it
predicts routes satisfy *more* often, and MoonLight is measured satisfying
*less* often. This strips the temporal operators away so the spatial operator
can be compared on its own.

Two references are computed, and they differ only under a positive lower bound:

* **shortest**: some location at shortest-path distance in the interval
  satisfies the argument. This is what the automaton and ``bench.compare``
  compute.
* **routes**: as above, but a route may revisit locations, so the reachable set
  is closed under adding cycles. Under the hop metric this admits every distance
  of the same parity onwards, so it is strictly more permissive.

Also monitors a lower bound of 2, which ``ReachAlgorithm.updateReachability``
looks unable to serve: it extends a path only while the accumulated distance is
already within the interval, so a first hop of 1 is pruned before distance 2 is
ever reached.

    python -m bench.isolate_somewhere --map 3 --steps 40
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import networkx as nx
import numpy as np

from bench.baselines.moonlight import measure_moonlight
from bench.scenarios import Scenario, swarmlab_scenario
from strel_automata.algebra import BooleanAlgebra
from strel_automata.automaton import StrelAutomaton
from strel_automata.monitor import Monitor
from strel_automata.spatial import Location, State
from strel_automata.specs import parse_expr

__all__ = ["main", "reference_routes", "reference_shortest"]


def reference_shortest(
    graph: nx.Graph, ego: Location, lower: int, upper: int, holds: set[Location]
) -> bool:
    """Some ``holds`` location sits at shortest-path distance in the interval."""
    lengths = nx.single_source_shortest_path_length(graph, ego, cutoff=upper)
    return any(node in holds for node, d in lengths.items() if lower <= d <= upper)


def reference_routes(
    graph: nx.Graph, ego: Location, lower: int, upper: int, holds: set[Location]
) -> bool:
    """As above, but over routes, which may revisit locations.

    A route reaching a location at distance ``d`` also reaches it at ``d + 2``,
    by stepping onto a neighbour and back, so the admissible distances are closed
    upwards in steps of two.
    """
    lengths = nx.single_source_shortest_path_length(graph, ego)
    for node, d in lengths.items():
        if node not in holds:
            continue
        # Any distance d, d+2, d+4, ... is realisable by a route, provided the
        # location has somewhere to step to and back.
        if graph.degree(node) == 0 and d == 0:
            reach = {d}
        else:
            reach = set(range(d, upper + 1, 2)) | ({d} if d <= upper else set())
        if any(lower <= r <= upper for r in reach):
            return True
    return False


def automaton_signal(scenario: Scenario, expr: object, ego: Location) -> np.ndarray:
    """The automaton's verdict for ``ego`` after each prefix."""
    machine = StrelAutomaton(
        expr,  # type: ignore[arg-type]
        BooleanAlgebra[State](),
        label_fn=scenario.make_label_fn(ego),
        locations=scenario.locations,
        dist_attr=scenario.dist_attr,
        ego=ego,
    )
    monitor = Monitor(machine)
    out = []
    for graph in scenario.graphs:
        monitor.step(graph)
        out.append(bool(monitor.verdict()))
    return np.array(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path("trajectory_data/swarmlab"))
    parser.add_argument("--map", type=int, default=3)
    parser.add_argument("--steps", type=int, default=40)
    parser.add_argument(
        "--bounds",
        default="1,2 2,3",
        help="space-separated lower,upper pairs to test",
    )
    parser.add_argument("--timeout", type=float, default=120.0)
    args = parser.parse_args(argv)

    scenario = swarmlab_scenario(args.root, args.map, max_steps=args.steps)
    stations = int(
        json.loads((args.root / f"map_{args.map}.json").read_text())["num_stations"]
    )
    drones = set(range(stations, scenario.locations))
    print(
        f"map {args.map}: {scenario.locations} locations "
        f"({stations} stations), {scenario.steps} steps"
    )

    for pair in args.bounds.split():
        lower, upper = (int(x) for x in pair.split(","))
        expr = parse_expr(f"somewhere^hops[{lower},{upper}] drone", syntax="strel")
        print(f"\n=== somewhere^hops[{lower},{upper}] drone ===")

        try:
            _, result = measure_moonlight(
                scenario,
                f"somewhere_{lower}_{upper}",
                expr,  # type: ignore[arg-type]
                egos=[stations],
                timeout_seconds=args.timeout,
            )
            moon = result.verdicts
        except Exception as err:  # noqa: BLE001 - report rather than abort
            print(f"  moonlight failed: {type(err).__name__}: {err}")
            continue

        # This operator is instantaneous, so the automaton's verdict after each
        # prefix is the operator's value at that timestep.
        auto = {ego: automaton_signal(scenario, expr, ego) for ego in scenario.egos}

        totals = dict.fromkeys(("shortest", "routes", "automaton"), 0)
        disagree: list[tuple[int, int, bool, bool, bool]] = []
        compared = 0
        for step, graph in enumerate(scenario.graphs):
            for ego in scenario.egos:
                short = reference_shortest(graph, ego, lower, upper, drones)
                route = reference_routes(graph, ego, lower, upper, drones)
                m = bool(moon[ego, step])
                a = bool(auto[ego][step])
                compared += 1
                totals["shortest"] += m == short
                totals["routes"] += m == route
                totals["automaton"] += m == a
                if m != short and len(disagree) < 8:
                    disagree.append((step, ego, a, m, route))

        print(f"  compared {compared} (location, timestep) pairs")
        for name, hits in totals.items():
            print(
                f"    moonlight vs {name:<10} {hits}/{compared} ({100 * hits / compared:.2f}%)"
            )
        if disagree:
            print("  first disagreements against the shortest-path reference:")
            for step, ego, a, m, route in disagree:
                print(
                    f"    t={step:<4} ego={ego:<3} automaton={a!s:<6}"
                    f" moonlight={m!s:<6} routes-reference={route}"
                )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
