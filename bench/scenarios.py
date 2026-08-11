"""Benchmark scenarios: a trace of spatial models, plus how to label them.

A scenario carries everything a monitor needs except the specification. Labels that
do not depend on the ego are read from node attributes, so the labelling function is
stateless and the trace is built once and reused.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from strel_automata.automaton import LabelFn
from strel_automata.data import Dimension, load_run
from strel_automata.spatial import Location, SpatialModel

__all__ = ["DegenerateTrace", "Scenario", "trajectory_scenario"]


class DegenerateTrace(Exception):
    """A trace whose spatial model never changes.

    Monitoring one measures the cost of re-evaluating a single graph, and nothing
    a temporal or spatial operator is written to detect ever happens. Worth
    refusing rather than reporting.
    """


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

    def name_of(self, ego: Location) -> str:
        return self.ego_names.get(ego, str(ego))

    def changed_steps(self) -> int:
        """How many timesteps have a different edge set from the one before."""
        edges = [frozenset(map(frozenset, g.edges)) for g in self.graphs]
        return sum(a != b for a, b in itertools.pairwise(edges))

    def check_dynamic(self) -> None:
        """Reject a trace whose graph never changes.

        :raises DegenerateTrace: if no timestep differs from its predecessor.
        """
        if len(self.graphs) > 1 and self.changed_steps() == 0:
            raise DegenerateTrace(
                f"{self.name}: the spatial model is identical at all"
                f" {len(self.graphs)} timesteps"
            )


def trajectory_scenario(
    root: Path | str,
    dimension: Dimension,
    index: int = 1,
    *,
    goal_radius: float = 20.0,
    max_steps: int | None = None,
    adjacency: str = "G_sense",
    stations: int = 2,
) -> Scenario:
    """Build a scenario from the trajectory data.

    The sensing graph is directed and reversed, so a spatial operator walking out
    from the ego follows the ego's *incoming* sensing edges.

    :param goal_radius: agents nearer the origin than this satisfy ``goal``.
    :param stations: how many agents, counting from index 0, also act as ground
        stations. Every agent is a ``drone``; a connectivity specification needs
        some of them to be a ``groundstation`` as well.
    :raises DegenerateTrace: if the resulting trace never changes.
    """
    run = load_run(
        root,
        dimension,
        index,
        adjacency=adjacency,
        directed=True,
        reverse=True,
        dist_attr="dist",
    )
    graphs = list(run.graphs if max_steps is None else run.graphs[:max_steps])
    for step, graph in enumerate(graphs):
        for _, _, data in graph.edges(data=True):
            data.update(hop=1.0, hops=1.0)
        for loc in graph.nodes:
            position = run.trajectories[step, loc, :2]
            graph.nodes[loc]["dist_to_goal"] = float(np.hypot(*position))

    def make_label_fn(ego: Location) -> LabelFn[str]:
        def label_fn(graph: SpatialModel, loc: Location, ap: str) -> bool:
            match ap:
                case "goal":
                    return graph.nodes[loc]["dist_to_goal"] < goal_radius
                case "label_agent":
                    return loc == ego
                case "drone":
                    return True
                case "groundstation":
                    return loc < stations
                case _:
                    raise KeyError(f"scenario: no label for {ap!r}")

        return label_fn

    scenario = Scenario(
        name=f"{dimension}_run{index}",
        graphs=graphs,
        locations=run.num_agents,
        make_label_fn=make_label_fn,
        egos=list(range(run.num_agents)),
        dist_attr="hops",
        predicates=frozenset({"goal", "label_agent", "drone", "groundstation"}),
    )
    scenario.check_dynamic()
    return scenario
