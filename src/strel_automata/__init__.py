"""Alternating automata for STREL, over decision diagrams.

A specification is rewritten into an untimed fragment, then run as an alternating
automaton whose states are ``(expression, location)`` pairs. States are declared
lazily, so only the reachable ones ever exist.

    >>> import networkx as nx
    >>> from logic_asts import parse_expr
    >>> from strel_automata import BooleanAlgebra, Monitor, StrelAutomaton
    >>> graph = nx.path_graph(3)
    >>> nx.set_edge_attributes(graph, 1.0, "dist")
    >>> automaton = StrelAutomaton(
    ...     parse_expr("G (a reach[0,2] b)", syntax="strel"),
    ...     BooleanAlgebra(),
    ...     label_fn=lambda g, loc, ap: ap == "a" or loc == 2,
    ...     locations=3,
    ... )
    >>> Monitor(automaton).run([graph, graph])
    True

:py:class:`BooleanAlgebra` gives a Boolean verdict; :py:class:`LatticeAlgebra` over
one of ``pollywog``'s lattices gives a quantitative one from the same transitions.
"""

from __future__ import annotations

from strel_automata.algebra import Algebra, BooleanAlgebra, LatticeAlgebra
from strel_automata.automaton import EMPTY, LabelFn, StrelAutomaton, negated
from strel_automata.data import (
    GRAPH_KEYS,
    Run,
    build_graphs,
    load_arrays,
    load_run,
)
from strel_automata.monitor import Monitor
from strel_automata.spatial import (
    Location,
    SpatialModel,
    State,
    Valuation,
    bounded_simple_paths,
    expand_escape,
    expand_reach,
)
from strel_automata.specs import (
    escape_cluster,
    establish_communication,
    mutual_reach,
    reach_avoid,
    reachable_from_goal,
    surround,
)
from strel_automata.spltl import check_spltl, to_spltl

__all__ = [
    "EMPTY",
    "GRAPH_KEYS",
    "Algebra",
    "BooleanAlgebra",
    "LabelFn",
    "LatticeAlgebra",
    "Location",
    "Monitor",
    "Run",
    "SpatialModel",
    "State",
    "StrelAutomaton",
    "Valuation",
    "bounded_simple_paths",
    "build_graphs",
    "check_spltl",
    "escape_cluster",
    "establish_communication",
    "expand_escape",
    "expand_reach",
    "load_arrays",
    "load_run",
    "mutual_reach",
    "negated",
    "reach_avoid",
    "reachable_from_goal",
    "surround",
    "to_spltl",
]
