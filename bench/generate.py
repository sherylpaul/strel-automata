"""Regenerating the trajectory datasets.

    python -m bench.generate --dim 2D --out trajectory_data
    python -m bench.generate --dim 3D --out trajectory_data --runs 100

Writes ``traj_{k}.npz`` and ``graph_{k}.npz`` per run, the layout
:py:func:`strel_automata.data.load_run` reads. Run ``k`` uses seed
``100 + (k - 1)``, so the output is deterministic and the defaults reproduce the
committed data exactly, for both datasets.
"""

from __future__ import annotations

import argparse
import json
import math
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt

__all__ = [
    "CONFIG_NAME",
    "Config2D",
    "Config3D",
    "derive_graphs",
    "generate_2d",
    "generate_3d",
    "graphs_2d",
    "graphs_3d",
    "read_config",
    "write_config",
]

type Array = npt.NDArray[np.float64]


@dataclass(frozen=True)
class Config2D:
    """Stochastic Dubins cars in a box."""

    agents: int = 100
    horizon: int = 500
    x_bounds: tuple[float, float] = (-50.0, 50.0)
    y_bounds: tuple[float, float] = (-50.0, 50.0)
    theta_bounds: tuple[float, float] = (0.0, 2 * math.pi)
    speed_bounds: tuple[float, float] = (0.0, 10.0)
    turn_bounds: tuple[float, float] = (-math.pi / 4, math.pi / 4)
    sensing_threshold: float = 20.0
    communication_threshold: float = 28.0
    fov_angle: float = math.pi / 4


@dataclass(frozen=True)
class Config3D:
    """Sphere-walking and free-roaming agents.

    The defaults reproduce the committed data. Note ``free_max_angle_change`` and
    ``free_max_radius_change`` differ from the values left in the original
    generation scripts; these are the ones the data was made with.
    """

    sphere_agents: int = 20
    free_agents: int = 10
    horizon: int = 500
    sphere_radius: float = 30.0
    free_lower: float = 40.0
    free_upper: float = 60.0
    sphere_max_angle_change: float = math.pi / 8
    free_max_angle_change: float = math.pi / 10
    free_max_radius_change: float = 0.5
    sensing_threshold: float = 20.0
    communication_threshold: float = 33.0


CONFIG_NAME = "config.json"
"""Records how a dataset was generated, beside its trajectories."""


def write_config(folder: Path, config: Config2D | Config3D) -> None:
    """Record the generation parameters next to the runs.

    Only the trajectories are stored; the graphs are a function of them and of
    these parameters, so the parameters have to travel with the data.
    """
    payload = dict(asdict(config))
    payload["kind"] = "2D" if isinstance(config, Config2D) else "3D"
    (folder / CONFIG_NAME).write_text(json.dumps(payload, indent=2))


def read_config(folder: Path | str) -> Config2D | Config3D:
    """Read back what :func:`write_config` wrote.

    :raises FileNotFoundError: if the dataset predates the config being written.
    """
    path = Path(folder) / CONFIG_NAME
    if not path.is_file():
        raise FileNotFoundError(
            f"generate: no {CONFIG_NAME} in {folder}; regenerate the dataset"
        )
    payload = json.loads(path.read_text())
    kind = payload.pop("kind")
    return Config2D(**payload) if kind == "2D" else Config3D(**payload)


def derive_graphs(
    traj: Array, config: Config2D | Config3D
) -> dict[str, npt.NDArray[np.generic]]:
    """The adjacency matrices for a trajectory, under its generation config."""
    if isinstance(config, Config2D):
        return graphs_2d(traj, config)
    return graphs_3d(traj, config)


# --------------------------------------------------------------------------
# 2D


def _step_2d(positions: Array, config: Config2D) -> Array:
    """One step: sample a speed and a turn per agent, then move and clip."""
    agents = positions.shape[0]
    speed = np.random.uniform(*config.speed_bounds, agents)
    turn = np.random.uniform(*config.turn_bounds, agents)

    theta = positions[:, 2] + turn
    theta = np.mod(theta, 2 * math.pi)
    moved = positions.copy()
    moved[:, 0] = positions[:, 0] + speed * np.cos(theta)
    moved[:, 1] = positions[:, 1] + speed * np.sin(theta)
    moved[:, 2] = theta
    moved[:, 0] = np.clip(moved[:, 0], *config.x_bounds)
    moved[:, 1] = np.clip(moved[:, 1], *config.y_bounds)
    return moved


def generate_2d(seed: int, config: Config2D) -> Array:
    """``(horizon + 1, agents, 3)`` of ``[x, y, theta]``."""
    np.random.seed(seed)
    traj = np.zeros((config.horizon + 1, config.agents, 3))
    traj[0] = np.random.uniform(
        low=[config.x_bounds[0], config.y_bounds[0], config.theta_bounds[0]],
        high=[config.x_bounds[1], config.y_bounds[1], config.theta_bounds[1]],
        size=(config.agents, 3),
    )
    for step in range(1, config.horizon + 1):
        traj[step] = _step_2d(traj[step - 1], config)
    return traj


def graphs_2d(traj: Array, config: Config2D) -> dict[str, npt.NDArray[np.generic]]:
    """Distance, sensing and communication graphs, one per timestep.

    Sensing is *directional*: ``i`` senses ``j`` when ``j`` is close and within
    ``i``'s field of view, so the matrix is asymmetric.
    """
    steps, agents = traj.shape[0], traj.shape[1]
    dist = np.zeros((steps, agents, agents))
    sense = np.zeros((steps, agents, agents), dtype=np.int8)
    comm = np.zeros((steps, agents, agents), dtype=np.int8)

    for t in range(steps):
        xy = traj[t, :, :2]
        delta = xy[None, :, :] - xy[:, None, :]
        d = np.linalg.norm(delta, axis=-1)
        np.fill_diagonal(d, 0.0)
        dist[t] = d

        bearing = np.arctan2(delta[:, :, 1], delta[:, :, 0])
        offset = np.abs(
            np.mod(bearing - traj[t, :, 2][:, None] + math.pi, 2 * math.pi) - math.pi
        )
        in_view = offset <= config.fov_angle
        sense[t] = ((d <= config.sensing_threshold) & in_view).astype(np.int8)
        comm[t] = (d <= config.communication_threshold).astype(np.int8)
        np.fill_diagonal(sense[t], 0)
        np.fill_diagonal(comm[t], 0)

    return {"G_dist": dist, "G_sense": sense, "G_comm": comm}


# --------------------------------------------------------------------------
# 3D


def _unit_sphere(count: int) -> Array:
    """``count`` directions drawn uniformly on the unit sphere."""
    points = np.random.randn(count, 3)
    return points / np.linalg.norm(points, axis=1, keepdims=True)


def _to_spherical(xyz: Array) -> tuple[Array, Array, Array]:
    radius = np.linalg.norm(xyz, axis=1)
    theta = np.arccos(np.clip(xyz[:, 2] / radius, -1.0, 1.0))
    phi = np.arctan2(xyz[:, 1], xyz[:, 0])
    return phi, theta, radius


def _to_cartesian(phi: Array, theta: Array, radius: Array) -> Array:
    return np.column_stack(
        (
            radius * np.sin(theta) * np.cos(phi),
            radius * np.sin(theta) * np.sin(phi),
            radius * np.cos(theta),
        )
    )


def generate_3d(seed: int, config: Config3D) -> Array:
    """``(horizon + 1, sphere + free, 3)`` of ``[x, y, z]``.

    Sphere agents walk at fixed radius; free agents also vary theirs. Both groups
    are seeded identically rather than sharing one stream, which is what the
    committed data was made with.
    """
    steps = config.horizon + 1

    np.random.seed(seed)
    start = config.sphere_radius * _unit_sphere(config.sphere_agents)
    phi, theta, _ = _to_spherical(start)
    sphere = np.zeros((steps, config.sphere_agents, 3))
    sphere[0] = start
    limit = config.sphere_max_angle_change
    for step in range(1, steps):
        theta = theta + np.random.uniform(-limit, limit, config.sphere_agents)
        phi = phi + np.random.uniform(-limit, limit, config.sphere_agents)
        sphere[step] = _to_cartesian(
            phi, theta, np.full(config.sphere_agents, config.sphere_radius)
        )

    np.random.seed(seed)
    directions = _unit_sphere(config.free_agents)
    radii = np.random.uniform(config.free_lower, config.free_upper, config.free_agents)
    free = np.zeros((steps, config.free_agents, 3))
    free[0] = directions * radii[:, None]
    angle, radius_delta = config.free_max_angle_change, config.free_max_radius_change
    for step in range(1, steps):
        # Spherical coordinates are recovered from the previous Cartesian position
        # rather than carried forward, so `arccos` re-wraps theta into [0, pi]
        # every step. Carrying them forward instead gives a different walk.
        phi_f, theta_f, radius_f = _to_spherical(free[step - 1])
        phi_f = phi_f + np.random.uniform(-angle, angle, config.free_agents)
        theta_f = theta_f + np.random.uniform(-angle, angle, config.free_agents)
        radius_f = np.clip(
            radius_f
            + np.random.uniform(-radius_delta, radius_delta, config.free_agents),
            config.free_lower,
            config.free_upper,
        )
        free[step] = _to_cartesian(phi_f, theta_f, radius_f)

    return np.concatenate([sphere, free], axis=1)


def graphs_3d(traj: Array, config: Config3D) -> dict[str, npt.NDArray[np.generic]]:
    """Within-group distance and sensing, cross-group communication.

    ``G_dist`` is zero for cross-group pairs, meaning "not computed" rather than
    "distance zero" -- a trap for anything that reads it as a weight.
    """
    steps, agents = traj.shape[0], traj.shape[1]
    same = np.zeros((agents, agents), dtype=bool)
    same[: config.sphere_agents, : config.sphere_agents] = True
    same[config.sphere_agents :, config.sphere_agents :] = True
    np.fill_diagonal(same, False)
    cross = ~same
    np.fill_diagonal(cross, False)

    dist = np.zeros((steps, agents, agents))
    sense = np.zeros((steps, agents, agents), dtype=np.int8)
    comm = np.zeros((steps, agents, agents), dtype=np.int8)
    for t in range(steps):
        d = np.linalg.norm(traj[t][:, None, :] - traj[t][None, :, :], axis=-1)
        dist[t] = np.where(same, d, 0.0)
        sense[t] = ((d <= config.sensing_threshold) & same).astype(np.int8)
        comm[t] = ((d <= config.communication_threshold) & cross).astype(np.int8)

    return {"G_dist": dist, "G_sense": sense, "G_comm": comm}


# --------------------------------------------------------------------------


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dim", choices=("2D", "3D"), required=True)
    parser.add_argument("--out", type=Path, default=Path("trajectory_data"))
    parser.add_argument("--runs", type=int, default=100)
    parser.add_argument("--seed", type=int, default=100, help="seed of run 1")
    # Config overrides. Default `None` means "leave the dataclass default alone",
    # so omitting them all reproduces the committed data.
    parser.add_argument(
        "--horizon", type=int, default=None, help="steps per run (2D and 3D)"
    )
    parser.add_argument(
        "--sensing-threshold",
        type=float,
        default=None,
        help="sensing radius (2D and 3D)",
    )
    parser.add_argument(
        "--communication-threshold",
        type=float,
        default=None,
        help="communication radius (2D and 3D)",
    )
    parser.add_argument("--agents", type=int, default=None, help="2D only")
    parser.add_argument("--fov-angle", type=float, default=None, help="2D only")
    parser.add_argument("--sphere-agents", type=int, default=None, help="3D only")
    parser.add_argument("--free-agents", type=int, default=None, help="3D only")
    parser.add_argument("--sphere-radius", type=float, default=None, help="3D only")
    args = parser.parse_args(argv)

    only_2d = ("agents", "fov_angle")
    only_3d = ("sphere_agents", "free_agents", "sphere_radius")
    wrong = only_3d if args.dim == "2D" else only_2d
    bad = [
        f"--{name.replace('_', '-')}"
        for name in wrong
        if getattr(args, name) is not None
    ]
    if bad:
        parser.error(f"{', '.join(bad)} not valid with --dim {args.dim}")

    shared = ("horizon", "sensing_threshold", "communication_threshold")
    fields = shared + (only_2d if args.dim == "2D" else only_3d)
    overrides = {
        name: getattr(args, name) for name in fields if getattr(args, name) is not None
    }
    config2 = Config2D(**overrides) if args.dim == "2D" else None
    config3 = Config3D(**overrides) if args.dim == "3D" else None

    folder = args.out / args.dim
    folder.mkdir(parents=True, exist_ok=True)
    config = config2 if config2 is not None else config3
    assert config is not None
    write_config(folder, config)

    for k in range(1, args.runs + 1):
        seed = args.seed + (k - 1)
        if config2 is not None:
            traj = generate_2d(seed, config2)
        else:
            assert config3 is not None
            traj = generate_3d(seed, config3)

        np.savez_compressed(folder / f"traj_{k}.npz", trajectories=traj)
        if k == 1 or k % 25 == 0:
            print(f"  run {k}: traj{traj.shape}, seed {seed}", flush=True)
    print(f"wrote {args.runs} runs to {folder}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
