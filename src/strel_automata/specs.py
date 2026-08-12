"""Specifications used in the benchmarks.

A ``dist_fn`` names the edge attribute a spatial operator measures with. Every
specification here uses ``^hops``, which no graph carries an attribute for, so each
edge counts as ``1.0`` and the distance is a hop count.

:py:func:`reachable_from_goal` and :py:func:`mutual_reach` take a strictly positive
lower bound. At a lower bound of zero the ego is its own candidate via the
zero-length path, which makes their spatial operators vacuous and collapses both to
statements about the ego alone. :py:func:`reach_avoid` keeps its zero lower bound,
where counting the ego is the intent.
"""

from __future__ import annotations

from logic_asts import parse_expr
from logic_asts.strel import STRELExpr

__all__ = [
    "escape_cluster",
    "establish_communication",
    "mutual_reach",
    "reach_avoid",
    "reachable_from_goal",
    "surround",
]


def _check_span(name: str, lower: int, upper: int) -> None:
    """Reject an interval the grammar cannot express.

    Intervals are non-degenerate, so an upper bound equal to the lower one is not a
    point interval that happens to be allowed -- it is a parse error.
    """
    if upper < lower:
        raise ValueError(f"specs: {name} must be at least {lower}, got {upper}")
    if upper == lower:
        raise ValueError(
            f"specs: {name}={upper} gives the point interval [{lower},{upper}],"
            f" which is not expressible; use at least {lower + 1}"
        )


def reachable_from_goal(
    hops: int = 3, *, horizon: int = 10, goal: str = "goal"
) -> STRELExpr[str]:
    """Some agent is reachable from a ``goal`` agent within ``hops`` edges.

    Traversal follows the ego's outgoing edges, so monitor this against a reversed
    graph to read it as *incoming* edges.

    :param hops: the largest hop distance that counts.
    :param horizon: the last timestep at which the property may hold.
    """
    _check_span("hops", 1, hops)
    _check_span("horizon", 0, horizon)
    return parse_expr(
        f"F[0,{horizon}] (somewhere^hops[1,{hops}] {goal})", syntax="strel"
    )


def mutual_reach(
    out_hops: int = 3,
    back_hops: int = 2,
    *,
    horizon: int = 10,
    goal: str = "goal",
    marker: str = "label_agent",
) -> STRELExpr[str]:
    """The ego both reaches and is reached by a ``goal`` agent.

    ``marker`` must hold at the ego location and nowhere else, so this is monitored
    one ego at a time rather than with the whole location set.

    :param out_hops: hops within which the ego finds the goal agent.
    :param back_hops: hops within which that agent finds the ego again.
    """
    _check_span("out_hops", 1, out_hops)
    _check_span("back_hops", 1, back_hops)
    _check_span("horizon", 0, horizon)
    return parse_expr(
        f"F[0,{horizon}] ({marker} & somewhere^hops[1,{out_hops}]"
        + f" ({goal} & somewhere^hops[1,{back_hops}] {marker}))",
        syntax="strel",
    )


def establish_communication(
    hops: int = 2,
    *,
    horizon: int = 100,
    always_horizon: int | None = None,
    drone: str = "drone",
    station: str = "groundstation",
) -> STRELExpr[str]:
    """Every drone stays connected, or reconnects within ``horizon`` steps.

    A drone is connected while another drone sits within ``hops`` of it; otherwise
    it has ``horizon`` steps to come within ``hops`` of a drone or a ground station.

    :param hops: the largest hop distance that counts as connected.
    :param horizon: how long a disconnected drone has to reconnect.
    :param always_horizon: bound the outer always, so MoonLight can monitor it too.
        The whole formula's horizon is then ``always_horizon + horizon``, which has
        to stay inside the trace.
    """
    _check_span("hops", 1, hops)
    _check_span("horizon", 0, horizon)
    return parse_expr(
        f"{_always(always_horizon)} ((somewhere^hops[1,{hops}] {drone})"
        + f" | F[0,{horizon}] (somewhere^hops[1,{hops}] ({drone} | {station})))",
        syntax="strel",
    )


def reach_avoid(
    hops: int = 2,
    *,
    horizon: int | None = None,
    obstacle: str = "obstacle",
    drone: str = "drone",
    station: str = "groundstation",
    goal: str = "goal",
) -> STRELExpr[str]:
    """Avoid obstacles throughout, and stay in touch with a station until the goal.

    The lower bound of the ``Reach`` is zero, so a drone that is itself a ground
    station is in touch with one at distance zero.

    :param hops: the largest hop distance to a ground station that counts.
    :param horizon: bound both temporal operators, so MoonLight can monitor it too.
        The until is bounded to the same span as the always, since an unbounded
        until has no finite horizon either.
    """
    _check_span("hops", 0, hops)
    if horizon is None:
        until = f"U {goal}"
    else:
        _check_span("horizon", 0, horizon)
        until = f"U[0,{horizon}] {goal}"
    return parse_expr(
        f"({_always(horizon)} !{obstacle})"
        + f" & (({drone} reach^hops[0,{hops}] {station}) {until})",
        syntax="strel",
    )


def escape_cluster(
    hops: int = 2, *, horizon: int | None = None, agent: str = "drone"
) -> STRELExpr[str]:
    """The ego always sits in an ``agent`` region stretching at least ``hops`` away.

    The interval of an ``Escape`` constrains its endpoints and not the path walked,
    so this enumerates paths without a length bound and is the most expensive
    specification here by construction. That is the point of including it.

    Held under an always rather than an eventually, so every timestep pays for the
    expansion; an eventually stops expanding once it is satisfied, which would
    understate the cost this is here to measure.

    An unbounded ``G`` outruns any finite trace, which MoonLight refuses. Passing a
    ``horizon`` gives ``G[0,horizon]`` instead, which it accepts, so the two
    monitors can be compared on the same property.

    ``agent`` defaults to ``drone``, which the trajectory scenario labels everywhere.
    That is deliberate here: the region is then the whole graph, which is the worst
    case for enumeration and so the sharpest test of the path budget. It also means
    the property reduces to asking whether anything sits ``hops`` away at all.

    TODO: ``hops`` is untuned. Sweep it so satisfaction lands mid-range.

    :param hops: how far the region must stretch, as a shortest-path hop count.
    :param horizon: bound the always, so MoonLight can monitor it too.
    """
    _check_span("hops", 0, hops)
    return parse_expr(
        f"{_always(horizon)} (escape^hops[{hops},] {agent})", syntax="strel"
    )


def _always(horizon: int | None) -> str:
    """``G``, bounded to ``horizon`` if one is given.

    An unbounded always has no finite horizon, which an offline monitor cannot
    evaluate against a finite trace.
    """
    if horizon is None:
        return "G"
    _check_span("horizon", 0, horizon)
    return f"G[0,{horizon}]"


def surround(
    hops: int = 1,
    *,
    horizon: int | None = None,
    inner: str = "goal",
    outer: str = "groundstation",
) -> STRELExpr[str]:
    """The ego is in an ``inner`` region enclosed by an ``outer`` one.

    ``Surround`` is not a node in the AST; it is the derived form

        phi1 & !(phi1 R[0,d] !(phi1 | phi2)) & !(E[d,] phi1)

    whose three conjuncts say: the ego is ``inner``; no route of at most ``hops``
    leaves the combined region; and no ``inner`` route escapes ``hops`` away. Being
    derived, it needs no new transition rule and renders to MoonLight unchanged.

    Both spatial operators appear negated, so this is the only specification here
    that exercises the De Morgan path through the expansions.

    ``inner`` must not be a predicate that holds everywhere. The trajectory
    scenario labels every agent a ``drone``, which would make ``!(inner | outer)``
    false at every location and collapse the middle conjunct to a tautology, so
    ``inner`` defaults to ``goal`` instead.

    TODO: ``hops`` and the ``inner``/``outer`` choice are untuned.

    :param hops: the enclosing distance, as a hop count.
    :param horizon: bound the always, so MoonLight can monitor it too.
    """
    _check_span("hops", 0, hops)
    return parse_expr(
        f"{_always(horizon)} ({inner}"
        + f" & !({inner} reach^hops[0,{hops}] !({inner} | {outer}))"
        + f" & !(escape^hops[{hops},] {inner}))",
        syntax="strel",
    )
