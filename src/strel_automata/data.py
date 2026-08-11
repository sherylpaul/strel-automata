"""Loading the bundled trajectory datasets as spatial models.

Each run is a pair of compressed archives: ``traj_k.npz`` holding one
``(T, N, 3)`` array of agent states, and ``graph_k.npz`` holding three ``(T, N, N)``
adjacency matrices -- ``G_dist``, ``G_sense`` and ``G_comm`` -- aligned with the
trajectory's time axis.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal, NamedTuple

import networkx as nx
import numpy as np
import numpy.typing as npt

from strel_automata.spatial import SpatialModel

__all__ = ["GRAPH_KEYS", "Run", "build_graphs", "load_arrays", "load_run"]

type Dimension = Literal["2D", "3D"]

GRAPH_KEYS = ("G_dist", "G_sense", "G_comm")
"""The adjacency matrices stored alongside each trajectory."""


class Run(NamedTuple):
    """One run: agent states over time, and one spatial model per timestep."""

    trajectories: npt.NDArray[np.float64]
    """``(T, N, 3)``: ``[x, y, theta]`` in 2D, ``[x, y, z]`` in 3D."""

    graphs: list[SpatialModel]
    """``T`` spatial models, one per timestep."""

    @property
    def num_agents(self) -> int:
        return int(self.trajectories.shape[1])

    @property
    def num_steps(self) -> int:
        return int(self.trajectories.shape[0])


def load_arrays(
    root: Path | str, dimension: Dimension, index: int
) -> tuple[npt.NDArray[np.float64], dict[str, npt.NDArray[np.float64]]]:
    """Read run ``index`` as raw arrays.

    :param root: the ``trajectory_data`` directory.
    :param index: the run number, as it appears in the filename.
    :raises FileNotFoundError: if either archive of the pair is missing.
    :raises ValueError: if the trajectory and adjacency shapes disagree.
    """
    base = Path(root) / dimension
    traj_path = base / f"traj_{index}.npz"
    graph_path = base / f"graph_{index}.npz"
    for path in (traj_path, graph_path):
        if not path.is_file():
            raise FileNotFoundError(f"data: no such run archive: {path}")

    with np.load(traj_path) as archive:
        trajectories = np.asarray(archive["trajectories"], dtype=np.float64)
    with np.load(graph_path) as archive:
        graphs = {
            key: np.asarray(archive[key], dtype=np.float64) for key in archive.files
        }

    steps, agents = trajectories.shape[0], trajectories.shape[1]
    for key, matrix in graphs.items():
        if matrix.shape != (steps, agents, agents):
            raise ValueError(
                f"data: {key} has shape {matrix.shape}, expected"
                f" {(steps, agents, agents)} to match the trajectory"
            )
    return trajectories, graphs


def build_graphs(
    adjacency: npt.NDArray[np.float64],
    weights: npt.NDArray[np.float64] | None = None,
    *,
    directed: bool = False,
    reverse: bool = False,
    dist_attr: str = "dist",
) -> list[SpatialModel]:
    """One spatial model per timestep of an ``(T, N, N)`` adjacency array.

    Every agent becomes a node whether or not it has edges, so the location set is
    the same at every timestep. An edge exists wherever ``adjacency`` is nonzero,
    carrying the matching entry of ``weights`` under ``dist_attr``, or ``1.0`` when
    ``weights`` is omitted. Zero-weight edges are kept, which matters where a
    distance matrix is zero for pairs that are nonetheless adjacent.

    :param directed: keep edge direction. Required for an asymmetric ``adjacency``;
        symmetrising one silently would discard the direction.
    :param reverse: flip every edge, so traversal follows incoming edges instead of
        outgoing ones. The identity on an undirected graph.
    :raises ValueError: if ``adjacency`` is asymmetric and ``directed`` is false.
    """
    if adjacency.ndim != 3 or adjacency.shape[1] != adjacency.shape[2]:
        raise ValueError(f"data: adjacency must be (T, N, N), got {adjacency.shape}")
    if weights is not None and weights.shape != adjacency.shape:
        raise ValueError(
            f"data: weights shape {weights.shape} does not match adjacency"
            f" {adjacency.shape}"
        )

    agents = adjacency.shape[1]
    models: list[SpatialModel] = []
    for step in range(adjacency.shape[0]):
        matrix = adjacency[step]
        if not directed and not np.array_equal(matrix, matrix.T):
            raise ValueError(
                f"data: adjacency is asymmetric at step {step}; pass directed=True"
                " to keep the direction"
            )

        graph: SpatialModel = nx.DiGraph() if directed else nx.Graph()
        graph.add_nodes_from(range(agents))
        rows, cols = np.nonzero(matrix)
        for i, j in zip(rows.tolist(), cols.tolist(), strict=True):
            if not directed and j < i:
                continue
            weight = 1.0 if weights is None else float(weights[step, i, j])
            source, target = (j, i) if reverse else (i, j)
            graph.add_edge(source, target, **{dist_attr: weight})
        models.append(graph)
    return models


def load_run(
    root: Path | str,
    dimension: Dimension,
    index: int,
    *,
    adjacency: str = "G_sense",
    weight: str | None = "G_dist",
    directed: bool = False,
    reverse: bool = False,
    dist_attr: str = "dist",
) -> Run:
    """Read run ``index`` and build its spatial models.

    :param adjacency: which stored matrix decides edges. ``G_dist`` is a distance
        matrix rather than an adjacency one, so using it makes every pair adjacent.
    :param weight: which stored matrix supplies edge weights, or ``None`` for unit
        weights. Note ``G_dist`` is zero for cross-group pairs in the 3D data, so
        pairing it with ``G_comm`` there yields zero-weight edges.
    :param reverse: flip every edge, so a spatial operator reaches a location along
        that location's outgoing edges rather than the ego's.
    :raises KeyError: if a named matrix is absent from the archive.
    """
    trajectories, graphs = load_arrays(root, dimension, index)
    for key in (adjacency, weight):
        if key is not None and key not in graphs:
            raise KeyError(f"data: {key!r} not in archive; have {sorted(graphs)}")

    models = build_graphs(
        graphs[adjacency],
        None if weight is None else graphs[weight],
        directed=directed,
        reverse=reverse,
        dist_attr=dist_attr,
    )
    return Run(trajectories=trajectories, graphs=models)
