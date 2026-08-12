"""Path enumeration for the spatial operators.

``Reach`` and ``Escape`` are expanded by walking the graph and folding the value of
their arguments over each path. Both folds are taken in the caller's
:py:class:`~strel_automata.algebra.Algebra`, and both accept a ``negate`` flag that
applies De Morgan by swapping the two folds and negating every leaf.

Enumeration is charged against a :py:class:`PathBudget`, which both counts paths and
optionally refuses to enumerate more than a fixed number. Refusal raises rather than
returning: a fold abandoned partway bounds the true value but does not determine it,
so there is no result to hand back.
"""

from __future__ import annotations

import math
from collections import deque
from collections.abc import Callable, Hashable, Iterable, Iterator, Mapping
from typing import cast, final

import networkx as nx
from logic_asts.spec import Expr
from logic_asts.strel import Escape, Reach, STRELExpr

from strel_automata.algebra import Algebra

__all__ = [
    "Location",
    "PathBudget",
    "PathBudgetExceeded",
    "SpatialModel",
    "State",
    "Valuation",
    "bounded_simple_paths",
    "expand_escape",
    "expand_reach",
]

type Location = int
"""A node of the spatial model."""

type State = tuple[Expr, Location]
"""An automaton state: a pending obligation, at a location."""

# `nx.Graph` is not subscriptable at runtime; only the laziness of a PEP 695 alias
# makes this legal.
type SpatialModel = nx.Graph[Location]
"""One timestep's graph, with edge weights naming distances."""

type Valuation[AP: Hashable, V] = Callable[[STRELExpr[AP], Location, bool], V]
"""Evaluate a subexpression at a location, optionally negated."""


class PathBudgetExceeded(Exception):
    """An expansion ran out of its path allowance.

    Carries the allowance rather than a partial result, since the fold it abandoned
    is only a bound on the value it was computing.
    """

    def __init__(self, limit: int) -> None:
        super().__init__(f"spatial: exceeded a path budget of {limit}")
        self.limit: int = limit


@final
class PathBudget:
    """An allowance of enumerated paths, shared by everything charged against it.

    A limit of ``None`` never refuses, which leaves the budget a pure counter.

    :param limit: how many paths may be enumerated before refusing.
    """

    def __init__(self, limit: int | None = None) -> None:
        if limit is not None and limit < 0:
            raise ValueError(f"spatial: path budget must be non-negative, got {limit}")
        self._limit: int | None = limit
        self._spent: int = 0

    @property
    def limit(self) -> int | None:
        return self._limit

    @property
    def spent(self) -> int:
        """How many paths have been charged."""
        return self._spent

    @property
    def exhausted(self) -> bool:
        return self._limit is not None and self._spent >= self._limit

    def charge(self) -> None:
        """Account for one path, refusing once the allowance is gone."""
        if self.exhausted:
            assert self._limit is not None
            raise PathBudgetExceeded(self._limit)
        self._spent += 1


def expand_reach[AP: Hashable, V](
    algebra: Algebra[State, V],
    valuation: Valuation[AP, V],
    graph: SpatialModel,
    phi: Reach[AP],
    loc: Location,
    *,
    dist_attr: str,
    negate: bool = False,
    budget: PathBudget | None = None,
) -> V:
    """Expand ``phi`` at ``loc``.

    Folds over every path leaving ``loc`` whose length lies in ``phi.interval``: the
    last location must satisfy ``phi.rhs`` and every earlier one ``phi.lhs``.

    :raises PathBudgetExceeded: if ``budget`` runs out before the fold settles.
    """
    lower, upper = _bounds(phi)
    attr = phi.dist_fn if phi.dist_fn is not None else dist_attr
    outer, inner, done, result = _folds(algebra, negate=negate)

    for edge_path in bounded_simple_paths(graph, loc, lower, upper, attr):
        # Charged before the path is used, and after the previous iteration's
        # short-circuit, so a fold that has already settled is never refused.
        if budget is not None:
            budget.charge()
        path = [loc, *(edge[1] for edge in edge_path)]
        term = valuation(phi.rhs, path[-1], negate)
        for earlier in reversed(path[:-1]):
            term = inner(term, valuation(phi.lhs, earlier, negate))
        result = outer(result, term)
        if done(result):
            break
    return result


def expand_escape[AP: Hashable, V](
    algebra: Algebra[State, V],
    valuation: Valuation[AP, V],
    graph: SpatialModel,
    phi: Escape[AP],
    loc: Location,
    *,
    dist_attr: str,
    negate: bool = False,
    budget: PathBudget | None = None,
) -> V:
    """Expand ``phi`` at ``loc``.

    Folds over every path from ``loc`` to a location whose *shortest-path* distance
    from ``loc`` lies in ``phi.interval``; every location on the path must satisfy
    ``phi.arg``. The interval constrains the endpoints, not the path walked.

    :raises PathBudgetExceeded: if ``budget`` runs out before the fold settles.
    """
    lower, upper = _bounds(phi)
    attr = phi.dist_fn if phi.dist_fn is not None else dist_attr
    outer, inner, done, result = _folds(algebra, negate=negate)

    lengths = cast(
        "Mapping[Location, float]",
        nx.shortest_path_length(graph, source=loc, weight=attr),
    )
    targets = {node for node, dist in lengths.items() if lower <= dist <= upper}
    if not targets:
        return result

    # Every location on the path has to satisfy `phi.arg`, so a path through a
    # location whose value annihilates the inner fold contributes the outer fold's
    # identity and cannot change the result. Dropping those locations before
    # enumerating replaces |L| in the path count with the size of the subgraph the
    # argument induces. Sound in both polarities: under negation the folds swap, so
    # the annihilator swaps with them, and a location failing `phi.arg` evaluates to
    # top and contributes the identity of the meet.
    #
    # Valuing each location once also removes the re-evaluation the fold below would
    # otherwise do per location per path.
    annihilates = algebra.is_top if negate else algebra.is_bottom
    values = {node: valuation(phi.arg, node, negate) for node in graph.nodes}
    if annihilates(values[loc]):
        return result
    live = [node for node, value in values.items() if not annihilates(value)]
    reachable = targets.intersection(live)
    if not reachable:
        return result
    # Endpoints keep their distance in the whole model, per the semantics; only the
    # walk is confined.
    walkable = graph.subgraph(live)

    # `all_simple_paths` yields the single-node path [loc] when loc is itself a
    # target, so the zero-distance case needs no seeding.
    paths = cast(
        "Iterable[list[Location]]",
        nx.all_simple_paths(walkable, source=loc, target=reachable),
    )
    for path in paths:
        if budget is not None:
            budget.charge()
        term = values[path[0]]
        for node in path[1:]:
            term = inner(term, values[node])
        result = outer(result, term)
        if done(result):
            break
    return result


def bounded_simple_paths(
    graph: SpatialModel,
    source: Location,
    lower: float,
    upper: float,
    dist_attr: str,
) -> Iterator[list[tuple[Location, Location, float]]]:
    """Every simple path leaving ``source`` whose length is within ``[lower, upper]``.

    Paths are yielded as edge lists carrying each edge's weight, empty for the
    zero-length path at ``source`` itself. Edge weights come from ``dist_attr``,
    defaulting to ``1.0`` where the attribute is absent.

    Adapted from ``networkx.all_simple_edge_paths`` to prune on cumulative distance.
    """

    def edges_from(node: Location) -> Iterable[tuple[Location, Location, float]]:
        return graph.edges(node, data=dist_attr, default=1.0)

    # Maps each node on the current path to the edge entering it and the cumulative
    # distance so far. A dict for O(1) membership plus insertion order.
    current: dict[Location | None, tuple[Location | None, Location, float] | None]
    current = {None: None}

    # Recursion as an explicit stack of outgoing-edge iterators, bootstrapped with a
    # dummy edge into `source` so the zero-length path is considered too.
    bootstrap: list[tuple[Location | None, Location, float]] = [(None, source, 0.0)]
    stack: deque[Iterator[tuple[Location | None, Location, float]]]
    stack = deque([iter(bootstrap)])

    while stack:
        next_edge = next((e for e in stack[-1] if e[1] not in current), None)
        if next_edge is None:
            stack.pop()
            _ = current.popitem()
            continue

        previous, node, weight = next_edge
        if previous is None:
            length = 0.0
        else:
            entering = current[previous]
            length = (entering[2] if entering is not None else 0.0) + weight

        if lower <= length <= upper:
            # The first two entries are the bootstrap dummies.
            yield cast(
                "list[tuple[Location, Location, float]]",
                [*current.values(), next_edge][2:],
            )

        if length <= upper and (graph.nodes - current.keys() - {node}):
            current[node] = (previous, node, length)
            stack.append(iter(edges_from(node)))


def _bounds[AP: Hashable](phi: Reach[AP] | Escape[AP]) -> tuple[float, float]:
    """The distance interval as a closed pair, unbounded ends filled in."""
    interval = phi.interval
    lower = interval.start if interval.start is not None else 0.0
    upper = interval.end if interval.end is not None else math.inf
    return lower, upper


def _folds[Q: Hashable, V](
    algebra: Algebra[Q, V], *, negate: bool
) -> tuple[Callable[[V, V], V], Callable[[V, V], V], Callable[[V], bool], V]:
    """The accumulator, combiner, short-circuit test and identity for a fold.

    Negating a disjunction of conjunctions gives a conjunction of disjunctions, so
    the two folds swap and the identity and short-circuit swap with them.
    """
    if negate:
        return algebra.meet, algebra.join, algebra.is_bottom, algebra.top
    return algebra.join, algebra.meet, algebra.is_top, algebra.bottom
