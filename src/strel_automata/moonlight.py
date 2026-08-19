"""Rendering a specification as a MoonLight script.

MoonLight monitors STREL from its own script language. :py:func:`to_moonlight`
prints an expression in that syntax so one specification can drive both this
package and MoonLight, rather than being written twice.

Rendering only. Nothing here imports ``moonlight``.

Render the expression as written, not the output of
:py:func:`~strel_automata.spltl.to_spltl`: MoonLight has its own timed operators,
so eliminating the intervals first would throw away what it is being given.
"""

from __future__ import annotations

import math
from collections.abc import Hashable, Iterator
from typing import Literal

from logic_asts.base import And, Implies, Not, Or, Variable
from logic_asts.base import Literal as BoolLiteral
from logic_asts.ltl import (
    Always,
    Eventually,
    Next,
    Release,
    StrongNext,
    StrongRelease,
    TimeInterval,
    Until,
    WeakUntil,
)
from logic_asts.spec import Expr
from logic_asts.strel import (
    DistanceInterval,
    Escape,
    Everywhere,
    Reach,
    Somewhere,
    STRELExpr,
)

__all__ = ["MoonlightUnsupported", "to_moonlight"]


class MoonlightUnsupported(Exception):
    """An operator MoonLight's script language cannot express."""


def to_moonlight[AP: Hashable](
    expr: STRELExpr[AP],
    *,
    name: str = "phi",
    domain: Literal["boolean", "minmax"] = "boolean",
    dist_attr: str = "hops",
    threshold: float | None = None,
) -> str:
    """Render ``expr`` as a complete MoonLight script.

    Atomic predicates become ``real`` signal variables compared against
    ``threshold``; MoonLight's formulas are boolean-typed, so a bare signal is a
    type error even under ``minmax``.

    The threshold is what the two domains disagree about. Under ``boolean`` a
    label arrives as ``0.0``/``1.0`` and ``0.5`` round-trips it. Under ``minmax``
    the label is a margin whose own value is the robustness, and MoonLight scores
    ``x > c`` as ``x - c``, so any nonzero threshold shifts every verdict by that
    constant. ``0.0`` is the only choice that leaves the margin intact, and it
    also reproduces the boolean reading ``margin > 0``.

    :param name: the formula's name, as passed to ``getMonitor``.
    :param domain: ``boolean`` for truth values, ``minmax`` for robustness.
    :param dist_attr: the edge attribute for spatial operators that do not name
        their own through ``dist_fn``.
    :param threshold: the cut an atomic predicate is compared against. Defaults
        to ``0.5`` under ``boolean`` and ``0.0`` under ``minmax``.
    :raises MoonlightUnsupported: for an operator with no MoonLight counterpart, or
        if one script would need two different edge attributes.
    """
    atoms = sorted({str(v) for v in _atoms(expr)})
    edges = {op.dist_fn or dist_attr for op in _spatial(expr)}
    if len(edges) > 1:
        raise MoonlightUnsupported(
            f"moonlight: one script declares one edge attribute, but the formula"
            f" uses {sorted(edges)}"
        )
    edge_attr = edges.pop() if edges else dist_attr
    cut = threshold if threshold is not None else (0.5 if domain == "boolean" else 0.0)

    signal = " ".join(f"real {atom};" for atom in atoms)
    return (
        f"signal {{ {signal} }}\n"
        f"space {{ edges {{ real {edge_attr}; }} }}\n"
        f"domain {domain};\n"
        f"formula {name} = {_render(expr, cut, edge_attr)};\n"
    )


def signal_variables[AP: Hashable](expr: STRELExpr[AP]) -> list[str]:
    """The atomic predicates of ``expr``, in the order :py:func:`to_moonlight`
    declares them.

    The caller has to build its signal array in this order; MoonLight matches
    variables positionally and a wrong order does not raise.
    """
    return sorted({str(v) for v in _atoms(expr)})


def _atoms[AP: Hashable](expr: STRELExpr[AP]) -> Iterator[object]:
    for node in expr.iter_subtree():
        if isinstance(node, Variable):
            yield node.name


def _spatial[AP: Hashable](
    expr: STRELExpr[AP],
) -> Iterator[Somewhere[AP] | Everywhere[AP] | Reach[AP] | Escape[AP]]:
    for node in expr.iter_subtree():
        if isinstance(node, Somewhere | Everywhere | Reach | Escape):
            yield node


def _bound(value: float | None, *, default: float) -> str:
    if value is None or (isinstance(value, float) and math.isinf(value)):
        return "inf" if default == math.inf else f"{float(default):.1f}"
    return f"{float(value):.1f}"


def _span(interval: TimeInterval | DistanceInterval) -> str:
    lower = _bound(interval.start, default=0.0)
    upper = _bound(interval.end, default=math.inf)
    return f"[{lower}, {upper}]"


def _unbounded(interval: TimeInterval | DistanceInterval) -> bool:
    """Whether the interval constrains nothing, i.e. it is ``[0, inf]``."""
    start = interval.start
    end = interval.end
    lower_open = start is None or float(start) == 0.0
    upper_open = end is None or math.isinf(float(end))
    return lower_open and upper_open


def _optional_span(interval: TimeInterval | DistanceInterval) -> str:
    """A span for an operator whose interval the grammar makes optional.

    MoonLight keeps a separate unbounded implementation for these, reached only by
    omitting the interval: ``globally`` with no interval folds over the whole
    remaining signal, while ``globally [0, inf]`` goes through the bounded sliding
    window, whose upper bound would run past the end of a finite trace. Emitting
    nothing is therefore not cosmetic -- it selects a different algorithm.

    Returns a trailing-spaced span, or the empty string when there is nothing to
    constrain.
    """
    return "" if _unbounded(interval) else f"{_span(interval)} "


def _render(expr: Expr, threshold: float, edge_attr: str) -> str:
    def sub(node: Expr) -> str:
        return _render(node, threshold, edge_attr)

    def metric(dist_fn: str | None) -> str:
        """A spatial operator without its own `dist_fn` uses the script's."""
        return dist_fn or edge_attr

    match expr:
        case BoolLiteral(value=value):
            return "true" if value else "false"

        case Variable(name=name):
            return f"({name} > {threshold})"

        case Not(arg=arg):
            return f"(! {sub(arg)})"

        case And(args=args):
            return "(" + " & ".join(sub(a) for a in args) + ")"

        case Or(args=args):
            return "(" + " | ".join(sub(a) for a in args) + ")"

        case Implies(lhs=lhs, rhs=rhs):
            return f"({sub(lhs)} -> {sub(rhs)})"

        case Eventually(arg=arg, interval=interval):
            return f"(eventually {_optional_span(interval)}{sub(arg)})"

        case Always(arg=arg, interval=interval):
            return f"(globally {_optional_span(interval)}{sub(arg)})"

        case Until(lhs=lhs, rhs=rhs, interval=interval):
            return f"({sub(lhs)} until {_optional_span(interval)}{sub(rhs)})"

        case Next(arg=arg, steps=steps):
            # MoonLight has one `next`, with no weak/strong distinction, so a
            # multi-step next has to be written out.
            return "(" + "next " * (steps or 1) + sub(arg) + ")"

        case Somewhere(arg=arg, interval=interval, dist_fn=fn):
            return f"(somewhere({metric(fn)}) {_optional_span(interval)}{sub(arg)})"

        case Everywhere(arg=arg, interval=interval, dist_fn=fn):
            return f"(everywhere({metric(fn)}) {_optional_span(interval)}{sub(arg)})"

        case Escape(arg=arg, interval=interval, dist_fn=fn):
            return f"(escape({metric(fn)}) {_span(interval)} {sub(arg)})"

        case Reach(lhs=lhs, rhs=rhs, interval=interval, dist_fn=fn):
            return f"({sub(lhs)} reach({metric(fn)}) {_span(interval)} {sub(rhs)})"

        case StrongNext():
            raise MoonlightUnsupported(
                "moonlight: `next` has no strong variant, and rendering a strong"
                " next as a weak one hides where the two disagree at the trace end"
            )

        case WeakUntil() | Release() | StrongRelease():
            raise MoonlightUnsupported(
                f"moonlight: no counterpart for {type(expr).__name__}; rewrite it in"
                " terms of until, eventually and globally first"
            )

        case _:
            raise MoonlightUnsupported(
                f"moonlight: no rendering for {type(expr).__name__}: {expr}"
            )
