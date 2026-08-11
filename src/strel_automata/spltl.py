"""Rewriting STREL into the fragment the transition relation is defined on.

The fragment drops time intervals from the temporal operators, keeps distance
intervals on the spatial ones, and admits only these nodes:

    Literal, Variable, Not, And, Or, Next, StrongNext,
    untimed Eventually, untimed Until, Reach, Escape

:py:func:`to_spltl` produces it and :py:func:`check_spltl` enforces it.
"""

from __future__ import annotations

from collections.abc import Callable, Hashable
from typing import cast

import attrs
from logic_asts.base import And, Literal, Not, Or, Variable
from logic_asts.ltl import (
    Always,
    Eventually,
    Next,
    StrongNext,
    StrongRelease,
    Until,
    WeakUntil,
)
from logic_asts.spec import Expr
from logic_asts.strel import Escape, Reach, STRELExpr

__all__ = ["check_spltl", "to_spltl"]

_EXPAND_LIMIT = 64
"""Cap on `expand()` passes, so a non-converging rewrite raises instead of hanging."""


def to_spltl[AP: Hashable](expr: STRELExpr[AP]) -> STRELExpr[AP]:
    """Rewrite an expression into the untimed fragment.

    :raises TypeError: if a node survives that the fragment does not admit.
    :raises RecursionError: if interval elimination does not converge.
    """
    result = _rewrite(_expand(expr)).normalize()
    check_spltl(result)
    return cast("STRELExpr[AP]", result)


def check_spltl(expr: Expr) -> None:
    """Assert that every node is in the fragment.

    :raises TypeError: naming the first offending node.
    """
    for node in expr.iter_subtree():
        match node:
            case Literal() | Variable() | Not() | And() | Or():
                continue
            case Next() | StrongNext():
                continue
            case Reach() | Escape():
                continue
            case Eventually(interval=interval) | Until(interval=interval):
                if not interval.is_untimed():
                    raise TypeError(f"spltl: timed operator survived rewriting: {node}")
            case _:
                raise TypeError(
                    f"spltl: {type(node).__name__} is not in the fragment: {node}"
                )


def _expand(expr: Expr) -> Expr:
    """Apply ``expand()`` until it reaches a fixpoint.

    One pass is not enough: ``Release`` and ``StrongRelease`` rewrite to nodes that
    still carry intervals, which only the next pass eliminates.
    """
    for _ in range(_EXPAND_LIMIT):
        expanded = expr.expand()
        if expanded == expr:
            return expr
        expr = expanded
    raise RecursionError(
        f"spltl: expand() did not converge in {_EXPAND_LIMIT} passes: {expr}"
    )


def _rewrite(expr: Expr) -> Expr:
    """Apply the fragment's rewrites bottom-up."""
    rewritten: dict[Expr, Expr] = {}
    for node in expr.iter_subtree():
        rewritten[node] = _rule(_map_children(node, rewritten.__getitem__))
    return rewritten[expr]


def _rule(node: Expr) -> Expr:
    """The three operators the fragment lacks, in terms of the ones it has.

    Children are already rewritten, and every interval is already untimed.
    """
    match node:
        case Always(arg=arg):
            # G x = !F !x
            return Not(Eventually(Not(arg)))
        case WeakUntil(lhs=lhs, rhs=rhs):
            # x W y = (x U y) | G x
            return Or((Until(lhs, rhs), Not(Eventually(Not(lhs)))))
        case StrongRelease(lhs=lhs, rhs=rhs):
            # x M y = y U (x & y)
            return Until(rhs, And((lhs, rhs)))
        case _:
            return node


def _map_children(node: Expr, fn: Callable[[Expr], Expr]) -> Expr:
    """Rebuild a node with each child replaced by ``fn`` of it."""
    # Every concrete node is an attrs class, but the `Expr` ABC is not, so the
    # checker cannot see `type(node)` as an attrs type.
    cls = cast("type[attrs.AttrsInstance]", type(node))
    inst = cast("attrs.AttrsInstance", node)

    changes: dict[str, Expr | tuple[Expr, ...]] = {}
    for field in attrs.fields(cls):
        value = getattr(node, field.name)
        if isinstance(value, Expr):
            changes[field.name] = fn(value)
        elif (
            isinstance(value, tuple)
            and value
            and all(isinstance(v, Expr) for v in value)
        ):
            changes[field.name] = tuple(fn(v) for v in cast("tuple[Expr, ...]", value))
    return cast("Expr", attrs.evolve(inst, **changes)) if changes else node
