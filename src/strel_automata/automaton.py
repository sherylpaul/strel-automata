"""The alternating automaton for a STREL specification.

States are ``(expression, location)`` pairs and exist only once :py:meth:`delta`
has asked for them, so the state set is never enumerated up front.

Negation is carried as a polarity argument rather than applied to a diagram, since
the weighted algebra has no complement. A state's expression records its polarity
by being wrapped in ``Not``, which :py:func:`negated` keeps free of double negation.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable, Iterable
from dataclasses import dataclass
from functools import reduce
from typing import cast, final

from logic_asts.base import And, Literal, Not, Or, Variable
from logic_asts.ltl import Eventually, Next, StrongNext, Until
from logic_asts.sere import Complement, Empty
from logic_asts.spec import Expr
from logic_asts.strel import Escape, Reach, STRELExpr

from strel_automata.algebra import Algebra
from strel_automata.spatial import (
    Location,
    PathBudget,
    SpatialModel,
    State,
    expand_escape,
    expand_reach,
)
from strel_automata.spltl import to_spltl

__all__ = ["EMPTY", "LabelFn", "SpatialStats", "StrelAutomaton", "negated"]


@dataclass
class SpatialStats:
    """Spatial work done since the automaton was built."""

    reach_calls: int = 0
    escape_calls: int = 0
    paths: int = 0

    def reset(self) -> None:
        self.reach_calls = self.escape_calls = self.paths = 0


type LabelFn[AP: Hashable] = Callable[[SpatialModel, Location, AP], bool | float]
"""Ground an atomic predicate at a location."""

EMPTY: Expr = Empty()
"""Matches only the empty word, so it holds exactly when the trace has ended."""


def negated(expr: Expr) -> Expr:
    """``expr`` under negation, without stacking negations.

    ``~`` picks the right operator per node kind -- ``Not`` for the logic nodes and
    ``Complement`` for :py:data:`EMPTY`, which is a SERE node.
    """
    if isinstance(expr, Not | Complement):
        return expr.arg
    return ~expr


@final
class StrelAutomaton[AP: Hashable, V]:
    """An alternating automaton over graph-valued input.

    :param expr: the specification; rewritten with
        :py:func:`~strel_automata.spltl.to_spltl` on construction.
    :param algebra: the value domain transitions are built in.
    :param label_fn: grounds an atomic predicate at a location.
    :param locations: the location set, or a count meaning ``range(count)``.
    :param dist_attr: the edge attribute holding distances, used by any spatial
        operator that does not name its own via ``dist_fn``.
    :param ego: the locations the specification is monitored at; every location by
        default.
    :param path_budget: how many paths one call to :py:meth:`delta` may enumerate
        before raising
        :py:class:`~strel_automata.spatial.PathBudgetExceeded`; unlimited by default.
        The allowance is per transition and shared by every spatial operator in it,
        including nested ones.
    """

    def __init__(
        self,
        expr: STRELExpr[AP],
        algebra: Algebra[State, V],
        *,
        label_fn: LabelFn[AP],
        locations: int | Iterable[Location],
        dist_attr: str = "dist",
        ego: Location | Iterable[Location] | None = None,
        path_budget: int | None = None,
    ) -> None:
        self._expr: Expr = to_spltl(expr)
        self._algebra: Algebra[State, V] = algebra
        self._label_fn: LabelFn[AP] = label_fn
        self._dist_attr: str = dist_attr
        self._path_budget: int | None = path_budget
        self._stats: SpatialStats = SpatialStats()

        self._locations: frozenset[Location] = frozenset(
            range(locations) if isinstance(locations, int) else locations
        )
        if ego is None:
            self._ego = self._locations
        elif isinstance(ego, int):
            self._ego = frozenset({ego})
        else:
            self._ego = frozenset(ego)

        if not self._ego:
            raise ValueError("automaton: needs at least one ego location")
        if not self._ego <= self._locations:
            outside = sorted(self._ego - self._locations)
            raise ValueError(f"automaton: ego locations outside the model: {outside}")

    @property
    def expr(self) -> Expr:
        """The rewritten specification."""
        return self._expr

    @property
    def algebra(self) -> Algebra[State, V]:
        return self._algebra

    @property
    def locations(self) -> frozenset[Location]:
        return self._locations

    @property
    def ego_locations(self) -> frozenset[Location]:
        return self._ego

    @property
    def path_budget(self) -> int | None:
        """The per-transition path allowance."""
        return self._path_budget

    @property
    def stats(self) -> SpatialStats:
        """Spatial work done so far, counted whether or not a budget is set."""
        return self._stats

    @property
    def initial(self) -> V:
        """The specification held at every ego location at once."""
        return reduce(
            self._algebra.meet,
            (self._var(self._expr, loc) for loc in sorted(self._ego)),
        )

    def is_accepting(self, state: State) -> bool:
        """Whether a pending obligation is discharged by the trace ending."""
        expr, _ = state
        return expr.is_nullable()

    def delta(self, state: State, graph: SpatialModel) -> V:
        """The obligations ``state`` leaves for the next step, given ``graph``.

        :raises ~strel_automata.spatial.PathBudgetExceeded: if this transition
            enumerates more paths than :py:attr:`path_budget` allows. Paths charged
            before the refusal still count towards :py:attr:`stats`.
        """
        expr, loc = state
        budget = PathBudget(self._path_budget)
        try:
            return self._delta(expr, loc, graph, negate=False, budget=budget)
        finally:
            self._stats.paths += budget.spent

    def _delta(
        self,
        expr: Expr,
        loc: Location,
        graph: SpatialModel,
        *,
        negate: bool,
        budget: PathBudget,
    ) -> V:
        algebra = self._algebra
        match expr:
            case Literal(value=value):
                return algebra.ground(value, negate=negate)

            case Empty():
                # Nothing follows the empty word, so any continuation refutes it.
                return algebra.top if negate else algebra.bottom

            case Variable(name=name):
                label = self._label_fn(graph, loc, cast("AP", name))
                return algebra.ground(label, negate=negate)

            case Not(arg=arg) | Complement(arg=arg):
                return self._delta(arg, loc, graph, negate=not negate, budget=budget)

            case And(args=args):
                combine = algebra.join if negate else algebra.meet
                return reduce(
                    combine,
                    (
                        self._delta(a, loc, graph, negate=negate, budget=budget)
                        for a in args
                    ),
                )

            case Or(args=args):
                combine = algebra.meet if negate else algebra.join
                return reduce(
                    combine,
                    (
                        self._delta(a, loc, graph, negate=negate, budget=budget)
                        for a in args
                    ),
                )

            case StrongNext(arg=arg):
                return self._var(self._polarize(arg, negate), loc)

            case Next(arg=arg):
                # A weak next is also discharged by the trace ending, so it carries
                # the empty-word state alongside its argument.
                pending = self._var(self._polarize(arg, negate), loc)
                ending = self._var(self._polarize(EMPTY, negate), loc)
                return (
                    algebra.meet(pending, ending)
                    if negate
                    else algebra.join(pending, ending)
                )

            case Eventually(arg=arg):
                unrolled = self._delta(arg, loc, graph, negate=negate, budget=budget)
                loop = self._var(self._polarize(expr, negate), loc)
                return (
                    algebra.meet(unrolled, loop)
                    if negate
                    else algebra.join(unrolled, loop)
                )

            case Until(lhs=lhs, rhs=rhs):
                head = self._delta(rhs, loc, graph, negate=negate, budget=budget)
                tail = self._delta(lhs, loc, graph, negate=negate, budget=budget)
                loop = self._var(self._polarize(expr, negate), loc)
                if negate:
                    return algebra.meet(head, algebra.join(tail, loop))
                return algebra.join(head, algebra.meet(tail, loop))

            case Reach():
                self._stats.reach_calls += 1
                return expand_reach(
                    algebra,
                    self._valuation(graph, budget),
                    graph,
                    expr,
                    loc,
                    dist_attr=self._dist_attr,
                    negate=negate,
                    budget=budget,
                )

            case Escape():
                self._stats.escape_calls += 1
                return expand_escape(
                    algebra,
                    self._valuation(graph, budget),
                    graph,
                    expr,
                    loc,
                    dist_attr=self._dist_attr,
                    negate=negate,
                    budget=budget,
                )

            case _:
                raise TypeError(f"automaton: no transition rule for {expr!r}")

    def _valuation(
        self, graph: SpatialModel, budget: PathBudget
    ) -> Callable[[Expr, Location, bool], V]:
        """Re-enter the transition relation, as the spatial expansions require.

        The budget travels with it, so a nested spatial operator draws on the same
        allowance as the one that asked for it.
        """

        def valuation(sub: Expr, at: Location, negate: bool) -> V:
            return self._delta(sub, at, graph, negate=negate, budget=budget)

        return valuation

    def _polarize(self, expr: Expr, negate: bool) -> Expr:
        return negated(expr) if negate else expr

    def _var(self, expr: Expr, loc: Location) -> V:
        return self._algebra.var((expr, loc))
