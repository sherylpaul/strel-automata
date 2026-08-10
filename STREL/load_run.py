"""Load and inspect one run (traj_k.npz + graph_k.npz) from trajectory_data/.

The two files always belong together: same agents, same time axis.

Usage:
    python load_run.py                  # 2D, run 1
    python load_run.py --dim 3D -k 7    # 3D, run 7
"""

import argparse
from dataclasses import dataclass
from pathlib import Path

import numpy as np

DATA_ROOT = Path(__file__).resolve().parent.parent / "trajectory_data"

# The files store no time vector: sampling is uniform with an implicit dt = 1.
DT = 1.0


@dataclass
class Run:
    """One simulation run: trajectories plus the three per-timestep graphs."""

    dim: str  # "2D" or "3D"
    k: int  # run index, 1..100
    traj: np.ndarray  # (T+1, N, 3) float64
    G_dist: np.ndarray  # (T+1, N, N) float64, symmetric, zero diagonal
    G_sense: np.ndarray  # (T+1, N, N) int8, directional in 2D
    G_comm: np.ndarray  # (T+1, N, N) int8, symmetric
    times: np.ndarray  # (T+1,) reconstructed time vector, 0..T

    @property
    def n_steps(self) -> int:
        """T: number of simulation steps (one less than the number of samples)."""
        return self.traj.shape[0] - 1

    @property
    def n_agents(self) -> int:
        return self.traj.shape[1]

    @property
    def xy(self) -> np.ndarray:
        """(T+1, N, 2) planar positions (2D) / (T+1, N, 3) positions (3D)."""
        return self.traj[:, :, :2] if self.dim == "2D" else self.traj

    @property
    def theta(self) -> np.ndarray:
        """(T+1, N) heading in [0, 2pi). 2D only -- column 2 is z in 3D."""
        if self.dim != "2D":
            raise AttributeError("heading is 2D-only; in 3D column 2 is z")
        return self.traj[:, :, 2]

    def neighbors(self, t: int, i: int, graph: str = "G_sense") -> np.ndarray:
        """Agents that agent `i` sees/reaches at time `t` on the given graph.

        For the directional 2D G_sense this is the out-neighbourhood: who i senses,
        not who senses i.
        """
        return np.nonzero(getattr(self, graph)[t, i])[0]


def load_run(k: int = 1, dim: str = "2D", root: Path = DATA_ROOT) -> Run:
    """Load traj_k.npz and graph_k.npz for run `k` of the `dim` dataset."""
    folder = root / dim
    traj = np.load(folder / f"traj_{k}.npz")["trajectories"]
    g = np.load(folder / f"graph_{k}.npz")

    run = Run(
        dim=dim,
        k=k,
        traj=traj,
        G_dist=g["G_dist"],
        G_sense=g["G_sense"],
        G_comm=g["G_comm"],
        times=np.arange(traj.shape[0]) * DT,
    )

    # traj and graph must share the same time axis and agent set
    assert run.G_dist.shape == (traj.shape[0], run.n_agents, run.n_agents)
    return run


def describe(run: Run) -> None:
    """Print the structure of a run: shapes, ranges, graph density."""
    print(f"=== {run.dim} run {run.k} ===")
    print(f"trajectories : {run.traj.shape} {run.traj.dtype}  (T+1, N, 3)")
    print(f"  T = {run.n_steps} steps, N = {run.n_agents} agents")
    print(f"  times      : {run.times[:4]} ... {run.times[-1]}  (dt = {DT}, implicit)")

    cols = "[x, y, theta]" if run.dim == "2D" else "[x, y, z]"
    print(f"  state      : {cols}")
    for j, name in enumerate(cols.strip("[]").split(", ")):
        col = run.traj[:, :, j]
        print(f"    {name:<6} min {col.min():8.3f}   max {col.max():8.3f}")

    if run.dim == "3D":
        r = np.linalg.norm(run.traj, axis=2)
        per_agent = ", ".join(f"{i}:{r[:, i].min():.1f}-{r[:, i].max():.1f}" for i in range(run.n_agents))
        print(f"  radius from origin per agent: {per_agent}")

    print("\ngraphs (one adjacency matrix per timestep, diagonal 0):")
    for name in ("G_dist", "G_sense", "G_comm"):
        A = getattr(run, name)
        symmetric = np.array_equal(A, A.transpose(0, 2, 1))
        if name == "G_dist":
            nz = A[A > 0]
            extra = f"dist in [{nz.min():.3f}, {nz.max():.3f}]" if nz.size else "all zero"
        else:
            deg = A.sum(axis=(1, 2)) / run.n_agents
            extra = f"{int(A.sum())} edges total, mean degree {deg.mean():.3f}"
        print(f"  {name:<8} {str(A.shape):<18} {str(A.dtype):<8} symmetric={symmetric!s:<5} {extra}")

    print("\nexamples:")
    print(f"  positions at t=10        -> run.xy[10]        {run.xy[10].shape}")
    print(f"  agent 3 trajectory       -> run.traj[:, 3]    {run.traj[:, 3].shape}")
    nb = run.neighbors(10, 3, "G_sense")
    print(f"  agent 3 senses at t=10   -> {nb.tolist()}")
    nb = run.neighbors(10, 3, "G_comm")
    print(f"  agent 3 comms at t=10    -> {nb.tolist()}")


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--dim", choices=["2D", "3D"], default="2D")
    p.add_argument("-k", type=int, default=1, help="run index, 1..100")
    args = p.parse_args()

    describe(load_run(args.k, args.dim))


if __name__ == "__main__":
    main()
