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
    "establish_communication",
    "mutual_reach",
    "reach_avoid",
    "reachable_from_goal",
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
    drone: str = "drone",
    station: str = "groundstation",
) -> STRELExpr[str]:
    """Every drone stays connected, or reconnects within ``horizon`` steps.

    A drone is connected while another drone sits within ``hops`` of it; otherwise
    it has ``horizon`` steps to come within ``hops`` of a drone or a ground station.

    :param hops: the largest hop distance that counts as connected.
    :param horizon: how long a disconnected drone has to reconnect.
    """
    _check_span("hops", 1, hops)
    _check_span("horizon", 0, horizon)
    return parse_expr(
        f"G ((somewhere^hops[1,{hops}] {drone})"
        + f" | F[0,{horizon}] (somewhere^hops[1,{hops}] ({drone} | {station})))",
        syntax="strel",
    )


def reach_avoid(
    hops: int = 2,
    *,
    obstacle: str = "obstacle",
    drone: str = "drone",
    station: str = "groundstation",
    goal: str = "goal",
) -> STRELExpr[str]:
    """Avoid obstacles throughout, and stay in touch with a station until the goal.

    The lower bound of the ``Reach`` is zero, so a drone that is itself a ground
    station is in touch with one at distance zero.

    :param hops: the largest hop distance to a ground station that counts.
    """
    _check_span("hops", 0, hops)
    return parse_expr(
        f"(G !{obstacle}) & (({drone} reach^hops[0,{hops}] {station}) U {goal})",
        syntax="strel",
    )
