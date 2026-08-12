"""Convert a SwarmLab run into the archive pair the benchmark loads.

SwarmLab writes a trace as one CSV row per (drone, timestep) plus a JSON
description of the map. The benchmark reads ``traj_{k}.npz`` and ``graph_{k}.npz``
under a dimension directory, and derives no adjacency of its own, so the
communication graph is built here.

Locations are ordered ground stations first, then drones, which lets the
``groundstation`` predicate stay a comparison against the station count.
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import numpy.typing as npt

__all__ = ["SwarmlabMap", "adjacency", "convert_run", "read_map", "read_trace"]

STATION_RADIUS = 40.0
"""Metres within which a ground station reaches another location."""

DRONE_RADIUS = 30.0
"""Metres within which two drones reach each other."""

STRIDE = 10
"""Timesteps per sample, subsampling SwarmLab's 10ms output to 100ms.

The topology changes far more slowly than the simulator steps: an edge persists
for 10-55s at the median and 0.46s at the shortest observed, so at the native
rate over 99% of steps re-present an unchanged graph. Sampling at 100ms keeps
every edge transition in all five maps, with roughly four samples across even
the shortest-lived edge, and brings a trace from 6001 steps to 601.
"""


@dataclass(frozen=True)
class SwarmlabMap:
    """The map a run was flown on.

    Positions follow the trace convention: ``x`` is east, ``y`` is north.
    """

    stations: npt.NDArray[np.float64]
    """``(S, 2)``: ground station positions."""

    buildings: npt.NDArray[np.float64]
    """``(B, 2)``: building centres."""

    goal: npt.NDArray[np.float64]
    """``(2,)``: the goal position."""

    building_width: float
    """Full width of a building, so its footprint radius is half this."""

    @property
    def num_stations(self) -> int:
        return int(self.stations.shape[0])


def read_map(path: Path | str) -> SwarmlabMap:
    """Read a map JSON emitted alongside a trace.

    :raises KeyError: if the file predates ``goal_positions`` being written.
    """
    data = json.loads(Path(path).read_text())
    if "goal_positions" not in data:
        raise KeyError(
            f"swarmlab: {path} has no goal_positions; it was written by a"
            " generator that omitted them"
        )
    goal = data["goal_positions"]
    return SwarmlabMap(
        stations=np.array(
            [[s["east"], s["north"]] for s in data["ground_stations"]], dtype=np.float64
        ).reshape(-1, 2),
        buildings=np.array(
            [[b["east"], b["north"]] for b in data["buildings"]], dtype=np.float64
        ).reshape(-1, 2),
        goal=np.array([goal["x"], goal["y"]], dtype=np.float64),
        building_width=float(data["map_properties"]["building_width"]),
    )


def read_trace(
    path: Path | str,
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.float64]]:
    """Read a trace CSV as ``(times, positions)``.

    ``positions`` is ``(T, D, 3)`` holding ``[x, y, z]`` per drone per timestep,
    with ``x`` east, ``y`` north and ``z`` the altitude.

    :raises ValueError: if a timestep does not carry a row for every drone.
    """
    with Path(path).open(newline="") as handle:
        rows = [
            (
                int(row["Drone"]),
                float(row["Time"]),
                float(row["East"]),
                float(row["North"]),
                float(row["Altitude"]),
            )
            for row in csv.DictReader(handle)
        ]
    if not rows:
        raise ValueError(f"swarmlab: {path} holds no samples")

    drones = sorted({row[0] for row in rows})
    times = sorted({row[1] for row in rows})
    if len(rows) != len(drones) * len(times):
        raise ValueError(
            f"swarmlab: {path} has {len(rows)} rows, expected"
            f" {len(drones)} drones x {len(times)} timesteps"
        )

    drone_index = {drone: i for i, drone in enumerate(drones)}
    time_index = {time: t for t, time in enumerate(times)}
    positions = np.zeros((len(times), len(drones), 3), dtype=np.float64)
    for drone, time, east, north, altitude in rows:
        positions[time_index[time], drone_index[drone]] = (east, north, altitude)
    return np.array(times, dtype=np.float64), positions


def adjacency(
    positions: npt.NDArray[np.float64],
    num_stations: int,
    *,
    station_radius: float = STATION_RADIUS,
    drone_radius: float = DRONE_RADIUS,
) -> tuple[npt.NDArray[np.float64], npt.NDArray[np.int8]]:
    """Pairwise distances and the communication graph, per timestep.

    Two locations are adjacent within ``station_radius`` when either is a ground
    station, and within ``drone_radius`` otherwise.

    :param positions: ``(T, N, 2)`` xy positions, stations occupying the first
        ``num_stations`` columns.
    :returns: ``(T, N, N)`` distances and a symmetric ``(T, N, N)`` adjacency with
        a zero diagonal.
    """
    offsets = positions[:, :, None, :] - positions[:, None, :, :]
    distances = np.hypot(offsets[..., 0], offsets[..., 1])

    count = positions.shape[1]
    is_station = np.arange(count) < num_stations
    radius = np.where(
        is_station[:, None] | is_station[None, :], station_radius, drone_radius
    )

    edges = (distances <= radius).astype(np.int8)
    edges[:, np.arange(count), np.arange(count)] = 0
    return distances, edges


def convert_run(
    trace_path: Path | str,
    map_path: Path | str,
    out_dir: Path | str,
    index: int,
    *,
    stride: int = STRIDE,
    max_steps: int | None = None,
    station_radius: float = STATION_RADIUS,
    drone_radius: float = DRONE_RADIUS,
) -> tuple[int, int]:
    """Write ``traj_{index}.npz``, ``graph_{index}.npz`` and ``map_{index}.json``.

    Ground stations are static, so they are broadcast across time and placed
    ahead of the drones in the location order.

    :param stride: keep every ``stride``-th timestep, to subsample a 10ms trace.
    :returns: the number of timesteps and locations written.
    """
    swarm_map = read_map(map_path)
    _, drones = read_trace(trace_path)
    drones = drones[::stride]
    if max_steps is not None:
        drones = drones[:max_steps]

    steps = drones.shape[0]
    stations = np.concatenate(
        [swarm_map.stations, np.zeros((swarm_map.num_stations, 1))], axis=1
    )
    trajectories = np.concatenate(
        [np.broadcast_to(stations, (steps, *stations.shape)), drones], axis=1
    )

    distances, edges = adjacency(
        trajectories[:, :, :2],
        swarm_map.num_stations,
        station_radius=station_radius,
        drone_radius=drone_radius,
    )

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(out / f"traj_{index}.npz", trajectories=trajectories)
    np.savez_compressed(
        out / f"graph_{index}.npz", G_dist=distances, G_sense=edges, G_comm=edges
    )
    (out / f"map_{index}.json").write_text(
        json.dumps(
            {
                "stations": swarm_map.stations.tolist(),
                "buildings": swarm_map.buildings.tolist(),
                "goal": swarm_map.goal.tolist(),
                "building_width": swarm_map.building_width,
                "num_stations": swarm_map.num_stations,
                "station_radius": station_radius,
                "drone_radius": drone_radius,
                "stride": stride,
            },
            indent=2,
        )
    )
    return steps, int(trajectories.shape[1])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--results",
        type=Path,
        required=True,
        help="SwarmLab results directory holding one subdirectory per map",
    )
    parser.add_argument(
        "--out", type=Path, required=True, help="destination dimension directory"
    )
    parser.add_argument(
        "--stride",
        type=int,
        default=STRIDE,
        help=f"keep every Nth timestep (default {STRIDE}, i.e. a 100ms period)",
    )
    parser.add_argument("--max-steps", type=int, default=None)
    parser.add_argument("--station-radius", type=float, default=STATION_RADIUS)
    parser.add_argument("--drone-radius", type=float, default=DRONE_RADIUS)
    args = parser.parse_args(argv)

    directories = sorted(p for p in args.results.iterdir() if p.is_dir())
    if not directories:
        print(f"swarmlab: no map directories under {args.results}", file=sys.stderr)
        return 1

    for index, directory in enumerate(directories, start=1):
        traces = sorted(directory.glob("trace_*.csv"))
        maps = sorted(directory.glob("*.json"))
        if not traces or not maps:
            print(f"skip: {directory.name} lacks a trace/map pair", file=sys.stderr)
            continue
        steps, locations = convert_run(
            traces[-1],
            maps[-1],
            args.out,
            index,
            stride=args.stride,
            max_steps=args.max_steps,
            station_radius=args.station_radius,
            drone_radius=args.drone_radius,
        )
        print(f"{directory.name} -> run {index}: {steps} steps, {locations} locations")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
