"""Folding a trace of spatial models through an automaton.

The monitor holds one diagram, the obligations outstanding after everything seen so
far. Each step substitutes every pending state for its transition, so the diagram's
size tracks the specification rather than the length of the trace.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable
from typing import final

from strel_automata.automaton import StrelAutomaton
from strel_automata.spatial import SpatialModel, State

__all__ = ["Monitor"]


@final
class Monitor[AP: Hashable, V]:
    """An online run of ``automaton`` over a trace.

    :param automaton: the automaton to run.
    """

    def __init__(self, automaton: StrelAutomaton[AP, V]) -> None:
        self._automaton: StrelAutomaton[AP, V] = automaton
        self._state: V = automaton.initial
        self._steps: int = 0

    @property
    def automaton(self) -> StrelAutomaton[AP, V]:
        return self._automaton

    @property
    def state(self) -> V:
        """The outstanding obligations, as a diagram."""
        return self._state

    @property
    def steps(self) -> int:
        """How many models have been consumed."""
        return self._steps

    @property
    def pending(self) -> set[State]:
        """The states the current obligations still depend on."""
        return self._automaton.algebra.support(self._state)

    def reset(self) -> None:
        """Return to the initial state, discarding the run so far."""
        self._state = self._automaton.initial
        self._steps = 0

    def step(self, graph: SpatialModel) -> None:
        """Consume one spatial model."""
        automaton = self._automaton
        algebra = automaton.algebra
        self._state = algebra.compose(
            self._state,
            {q: automaton.delta(q, graph) for q in algebra.support(self._state)},
        )
        self._steps += 1

    def verdict(self) -> bool | float:
        """The value of the run if the trace ended here.

        Non-destructive, so it may be read after every :py:meth:`step` for an online
        verdict, and before any step for the empty trace.
        """
        automaton = self._automaton
        algebra = automaton.algebra
        return algebra.finalize(
            self._state,
            {q: automaton.is_accepting(q) for q in algebra.support(self._state)},
        )

    def run(self, trace: Iterable[SpatialModel]) -> bool | float:
        """Consume a whole trace and return its verdict."""
        for graph in trace:
            self.step(graph)
        return self.verdict()
