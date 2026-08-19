"""Benchmark scenarios: a trace of spatial models, plus how to label them.

A scenario carries everything a monitor needs except the specification. Labels that
do not depend on the ego are read from node attributes, so the labelling function is
stateless and the trace is built once and reused.
"""

from __future__ import annotations

import itertools
import json
import math
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import cast

import numpy as np

from bench.generate import derive_graphs, read_config
from strel_automata.automaton import LabelFn
from strel_automata.data import Dimension, build_graphs
from strel_automata.spatial import Location, SpatialModel

__all__ = [
    "DegenerateTrace",
    "Scenario",
    "ScenarioComplexity",
    "swarmlab_scenario",
    "trajectory_scenario",
]


class DegenerateTrace(Exception):
    """A trace whose spatial model never changes.

    Monitoring one measures the cost of re-evaluating a single graph, and nothing
    a temporal or spatial operator is written to detect ever happens. Worth
    refusing rather than reporting.
    """


@dataclass(frozen=True)
class ScenarioComplexity:
    """Cheap graph and neighborhood summaries for one scenario trace."""

    mean_edges: float
    p95_edges: float
    edge_churn_rate: float
    mean_out_degree: float
    p95_two_hop_neighborhood: float


def _percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(int(fraction * (len(ordered) - 1)), len(ordered) - 1)
    return float(ordered[index])


@dataclass(frozen=True)
class Scenario:
    """A trace to monitor, with its locations and labelling."""

    name: str
    graphs: Sequence[SpatialModel]
    locations: int
    make_label_fn: Callable[[Location], LabelFn[str]]
    """Built per ego, since a marker predicate depends on which ego is monitored."""

    egos: Sequence[Location]
    dist_attr: str = "hops"
    ego_names: Mapping[Location, str] = field(default_factory=dict)
    predicates: frozenset[str] = frozenset()
    """Atomic predicates this scenario can label. A specification needing one it
    lacks cannot be monitored here."""

    @property
    def steps(self) -> int:
        return len(self.graphs)

    @cached_property
    def complexity(self) -> ScenarioComplexity:
        """Scenario-derived graph summaries, shared by every tool on the trace."""
        edge_counts: list[float] = []
        out_degrees: list[float] = []
        two_hop_sizes: list[float] = []
        edge_sets: list[frozenset[tuple[Location, Location]]] = []

        for graph in self.graphs:
            edge_counts.append(float(graph.number_of_edges()))
            edge_sets.append(
                frozenset(cast("Iterable[tuple[Location, Location]]", graph.edges))
            )

            # ``neighbors`` is ``successors`` on a directed graph and the
            # adjacency on an undirected one, which the SwarmLab graphs are.
            successors = {
                loc: tuple(cast("Iterable[Location]", graph.neighbors(loc)))
                for loc in graph.nodes
            }
            # The successors are what a spatial operator branches over, so count
            # those rather than edges: on an undirected graph an edge is a
            # successor of both its endpoints, and dividing edges by locations
            # would report half the branching factor.
            successor_count = sum(len(nodes) for nodes in successors.values())
            out_degrees.append(
                successor_count / self.locations if self.locations else 0.0
            )
            for loc in graph.nodes:
                one_hop = set(successors[loc])
                two_hop = set(one_hop)
                for neighbor in one_hop:
                    two_hop.update(successors.get(neighbor, ()))
                two_hop.discard(loc)
                two_hop_sizes.append(float(len(two_hop)))

        edge_events = sum(
            len(before - after) + len(after - before)
            for before, after in itertools.pairwise(edge_sets)
        )
        intervals = max(len(edge_sets) - 1, 1)
        return ScenarioComplexity(
            mean_edges=sum(edge_counts) / len(edge_counts) if edge_counts else 0.0,
            p95_edges=_percentile(edge_counts, 0.95),
            edge_churn_rate=edge_events / intervals if len(edge_sets) > 1 else 0.0,
            mean_out_degree=sum(out_degrees) / len(out_degrees) if out_degrees else 0.0,
            p95_two_hop_neighborhood=_percentile(two_hop_sizes, 0.95),
        )

    def name_of(self, ego: Location) -> str:
        return self.ego_names.get(ego, str(ego))

    def changed_steps(self) -> int:
        """How many timesteps differ observably from the one before.

        A monitor sees two things: the edges, and which locations satisfy which
        predicate. Both count, so a trace whose graph is permanently empty is still
        dynamic if its labels move. Edges are compared with their direction intact,
        the sensing graph being directed.
        """
        states = [self._observable(graph) for graph in self.graphs]
        return sum(a != b for a, b in itertools.pairwise(states))

    def _observable(
        self, graph: SpatialModel
    ) -> tuple[frozenset[tuple[Location, Location]], tuple[frozenset[Location], ...]]:
        """What a monitor can distinguish about one timestep."""
        edges = frozenset(cast("Iterable[tuple[Location, Location]]", graph.edges))
        if not self.egos:
            return edges, ()
        # Any ego will do: a marker predicate is constant over the trace for a fixed
        # ego, so it contributes nothing either way.
        label_fn = self.make_label_fn(self.egos[0])
        # A quantitative label is a margin, so satisfaction is its sign rather than
        # its truthiness: -inf is truthy and 0.0 is not.
        labels = tuple(
            frozenset(loc for loc in graph.nodes if float(label_fn(graph, loc, ap)) > 0)
            for ap in sorted(self.predicates)
        )
        return edges, labels

    def check_dynamic(self) -> None:
        """Reject a trace that no monitor could distinguish from a still image.

        :raises DegenerateTrace: if no timestep differs from its predecessor.
        """
        if len(self.graphs) > 1 and self.changed_steps() == 0:
            raise DegenerateTrace(
                f"{self.name}: neither the edges nor the labels change across"
                f" {len(self.graphs)} timesteps"
            )


def trajectory_scenario(
    root: Path | str,
    dimension: Dimension,
    index: int = 1,
    *,
    goal_radius: float = 20.0,
    obstacle_center: tuple[float, float] = (35.0, 0.0),
    obstacle_radius: float = 10.0,
    max_steps: int | None = None,
    adjacency: str = "G_sense",
    stations: int = 2,
    quantitative: bool = False,
    tag: str = "",
) -> Scenario:
    """Build a scenario from the trajectory data.

    The sensing graph is directed and reversed, so a spatial operator walking out
    from the ego follows the ego's *incoming* sensing edges.

    Both ``goal`` and ``obstacle`` are decided on the xy projection, so they mean the
    same thing in 3D as in 2D.

    TODO: the defaults below are a first cut, not a tuned sweep. ``obstacle`` was
    sized against ``G !obstacle``, which fails an ego that touches the disc at any
    timestep: on 2D run 1 this disc holds 1.6% of (agent, timestep) pairs, which
    leaves 77% of agents satisfying that conjunct.

    :param goal_radius: agents nearer the origin than this satisfy ``goal``.
    :param obstacle_center: centre of the ``obstacle`` disc, in xy.
    :param obstacle_radius: radius of the ``obstacle`` disc. Zero disables it, which
        makes ``obstacle`` false everywhere rather than unlabelled.
    :param stations: how many agents, counting from index 0, also act as ground
        stations. Every agent is a ``drone``; a connectivity specification needs
        some of them to be a ``groundstation`` as well.
    :param quantitative: label with margins rather than booleans, for the lattice
        algebra. ``goal`` and ``obstacle`` carry a signed distance in position
        units; the marker predicates are a hard fact with no natural magnitude and
        take the lattice bounds, so they never decide a max-min value.
    :param tag: distinguishes datasets that share a dimension and run index, as
        the density sweep's regenerated roots do. Without it those scenarios all
        answer to the same name and a merge over them pools distinct traces.
    :raises DegenerateTrace: if the resulting trace never changes.
    """
    folder = Path(root) / dimension
    path = folder / f"traj_{index}.npz"
    if not path.is_file():
        raise FileNotFoundError(f"scenario: no such run archive: {path}")
    with np.load(path) as archive:
        trajectories = np.asarray(archive["trajectories"], dtype=np.float64)

    # Only the trajectories are stored. The adjacency matrices are a function of
    # them and of the generation parameters, and are two orders of magnitude
    # larger, so they are rebuilt here rather than committed.
    config = read_config(folder)
    matrices = derive_graphs(trajectories, config)
    built = build_graphs(
        np.asarray(matrices[adjacency], dtype=np.float64),
        np.asarray(matrices["G_dist"], dtype=np.float64),
        directed=True,
        reverse=True,
        dist_attr="dist",
    )

    graphs = built if max_steps is None else built[:max_steps]
    for step, graph in enumerate(graphs):
        for _, _, data in graph.edges(data=True):
            data.update(hop=1.0, hops=1.0)
        for loc in graph.nodes:
            position = trajectories[step, loc, :2]
            graph.nodes[loc]["dist_to_goal"] = float(np.hypot(*position))
            offset = position - np.asarray(obstacle_center)
            graph.nodes[loc]["dist_to_obstacle"] = float(np.hypot(*offset))

    def make_label_fn(ego: Location) -> LabelFn[str]:
        def marker(held: bool) -> bool | float:
            if not quantitative:
                return held
            return math.inf if held else -math.inf

        def label_fn(graph: SpatialModel, loc: Location, ap: str) -> bool | float:
            match ap:
                case "goal":
                    margin = goal_radius - graph.nodes[loc]["dist_to_goal"]
                    return margin if quantitative else margin > 0
                case "obstacle":
                    margin = obstacle_radius - graph.nodes[loc]["dist_to_obstacle"]
                    return margin if quantitative else margin > 0
                case "label_agent":
                    return marker(loc == ego)
                case "drone":
                    return marker(True)
                case "groundstation":
                    return marker(loc < stations)
                case _:
                    raise KeyError(f"scenario: no label for {ap!r}")

        return label_fn

    scenario = Scenario(
        name=f"{dimension}_{tag}_run{index}" if tag else f"{dimension}_run{index}",
        graphs=graphs,
        locations=int(trajectories.shape[1]),
        make_label_fn=make_label_fn,
        egos=list(range(int(trajectories.shape[1]))),
        dist_attr="hops",
        predicates=frozenset(
            {"goal", "obstacle", "label_agent", "drone", "groundstation"}
        ),
    )
    scenario.check_dynamic()
    return scenario


def swarmlab_scenario(
    root: Path | str,
    index: int = 1,
    *,
    goal_radius: float = 20.0,
    max_steps: int | None = None,
    quantitative: bool = False,
) -> Scenario:
    """Build a scenario from a converted SwarmLab run.

    Unlike :func:`trajectory_scenario`, the goal and the obstacles are read from
    the map written beside the archives rather than fixed in code, because a
    SwarmLab arena places them where the map says. The archives are read directly
    rather than through :func:`load_run`, since these runs are indexed by map
    rather than split across a ``2D``/``3D`` directory.

    Locations are the ground stations followed by the drones, matching
    :mod:`bench.swarmlab`. Only the drones are egos: the specifications are
    written about drones, and a station never moves.

    :param root: the directory holding ``traj_``/``graph_``/``map_`` archives.
    :param goal_radius: drones nearer the goal than this satisfy ``goal``. The
        original pipeline used 0.5m, which no drone ever achieved.
    :param quantitative: label with margins rather than booleans, for the lattice
        algebra, as :func:`trajectory_scenario` does. Without it a lattice run
        over these maps monitors Boolean labels lifted to the lattice bounds, so
        every verdict saturates and no margin decides anything.
    :raises FileNotFoundError: if either archive of the pair is missing.
    :raises DegenerateTrace: if the resulting trace never changes.
    """
    base = Path(root)
    traj_path = base / f"traj_{index}.npz"
    graph_path = base / f"graph_{index}.npz"
    for path in (traj_path, graph_path):
        if not path.is_file():
            raise FileNotFoundError(f"swarmlab: no such run archive: {path}")

    with np.load(traj_path) as archive:
        trajectories = np.asarray(archive["trajectories"], dtype=np.float64)
    with np.load(graph_path) as archive:
        sensing = np.asarray(archive["G_sense"], dtype=np.float64)
        distances = np.asarray(archive["G_dist"], dtype=np.float64)

    description = json.loads((base / f"map_{index}.json").read_text())
    stations = int(description["num_stations"])
    goal = np.asarray(description["goal"], dtype=float)
    buildings = np.asarray(description["buildings"], dtype=float).reshape(-1, 2)
    # The map records a full width; a footprint radius is half of it.
    obstacle_radius = float(description["building_width"]) / 2.0

    # The communication graph is symmetric, so there is no direction to reverse.
    built = build_graphs(sensing, distances, directed=False, dist_attr="dist")
    graphs = built if max_steps is None else built[:max_steps]
    for step, graph in enumerate(graphs):
        for _, _, data in graph.edges(data=True):
            data.update(hop=1.0, hops=1.0)
        for loc in graph.nodes:
            position = trajectories[step, loc, :2]
            graph.nodes[loc]["dist_to_goal"] = float(np.hypot(*(position - goal)))
            # Negative clearance means the location is inside a footprint. The
            # original took an absolute value here, which made `obstacle` true
            # only on the boundary and so never true in practice.
            gaps = np.hypot(*(buildings - position).T) - obstacle_radius
            graph.nodes[loc]["clearance"] = float(gaps.min()) if gaps.size else np.inf

    def make_label_fn(ego: Location) -> LabelFn[str]:
        def marker(held: bool) -> bool | float:
            if not quantitative:
                return held
            return math.inf if held else -math.inf

        def label_fn(graph: SpatialModel, loc: Location, ap: str) -> bool | float:
            match ap:
                case "goal":
                    if quantitative:
                        return goal_radius - graph.nodes[loc]["dist_to_goal"]
                    return graph.nodes[loc]["dist_to_goal"] < goal_radius
                case "obstacle":
                    # Clearance is positive outside a footprint, so the margin by
                    # which `obstacle` holds is its negation.
                    if quantitative:
                        return -graph.nodes[loc]["clearance"]
                    return graph.nodes[loc]["clearance"] <= 0.0
                case "label_agent":
                    return marker(loc == ego)
                case "drone":
                    return marker(loc >= stations)
                case "groundstation":
                    return marker(loc < stations)
                case _:
                    raise KeyError(f"scenario: no label for {ap!r}")

        return label_fn

    scenario = Scenario(
        name=f"swarmlab_map{index}",
        graphs=graphs,
        locations=int(trajectories.shape[1]),
        make_label_fn=make_label_fn,
        egos=list(range(stations, int(trajectories.shape[1]))),
        dist_attr="hops",
        predicates=frozenset(
            {"goal", "obstacle", "label_agent", "drone", "groundstation"}
        ),
    )
    scenario.check_dynamic()
    return scenario
