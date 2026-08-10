"""Formula 1 on run 1 of the 2D dataset, over the REVERSED sensing graph.

    F_[0,10] ( Somewhere_[0,l]^hop goal )

    python STREL/experiment_2d_formula_1.py

Produces a spatio-temporal verdict: for every agent, at every timestep, whether
the property holds. The verdict is reported on t = 0..40 only -- see "truncate
the tail" below.

Two caveats worth knowing before using the numbers
--------------------------------------------------
* The dataset carries no goal labels, so `goal` here is a placeholder region.
* MoonLight's spatial operators label their output one grid point early:
  `somewhere[0,0]` should equal the bare atomic predicate but differs on 103 of
  5100 (agent, timestep) pairs, which re-labelling to the next grid point cuts
  to 3. The atomic predicate alone is exact, so this is not a problem with the
  encoding here. Verdicts at instants where the truth value flips are therefore
  suspect.

Why the graph is reversed
-------------------------
The STL-GO property uses *incoming* edges: it asks whether the current agent
can be reached FROM a goal-satisfying agent. STREL's `somewhere` instead
follows *outgoing* paths from the location where the formula is evaluated.
Reversing every sensing edge makes the two directions agree: an original edge
i -> j becomes j -> i.

This only touches the edge directions. Positions, trajectories, goal labels and
timestamps are left exactly as they are.

Distances are hop counts: every edge has weight 1, so a spatial bound [0, l]
means "at most l edges traversed".
"""

import os
from pathlib import Path

if "JAVA_HOME" not in os.environ:
    import jdk4py

    os.environ["JAVA_HOME"] = str(jdk4py.JAVA_HOME)

import numpy as np
from moonlight import ScriptLoader

from load_run import load_run

RUN = 1
HOPS = 2  # l: maximum number of edges to a goal-satisfying agent
HORIZON = 10.0  # the [0, 10] temporal bound
GOAL_X = 25.0

run = load_run(RUN, "2D")
times = run.times.tolist()

# --- the goal label ---------------------------------------------------------
# The dataset ships no goal labels, so we use a placeholder: an agent is a goal
# if it lies in the target half-plane x > GOAL_X. Replace this array with the
# real labels when you have them -- shape (timesteps, agents).
goal = (run.traj[:, :, 0] > GOAL_X).astype(float)

# --- the signal -------------------------------------------------------------
# Location-major, as MoonLight requires: signal[agent][time][variable].
# `goal` rides along as a fourth variable so the formula can refer to it.
values = np.concatenate([run.traj, goal[:, :, None]], axis=2)
signal = np.transpose(values, (1, 0, 2)).tolist()

# --- the reversal ------------------------------------------------------------
# Transposing the adjacency matrix at each timestep flips every edge: entry
# [i, j] becomes [j, i]. G_sense is directional in 2D (agent i senses j only if
# j is inside i's field of view), so this genuinely changes the graph.
sensing = run.G_sense
reversed_sensing = sensing.transpose(0, 2, 1)

# One edge list per timestep, every edge weighted 1 (hop distance). Self-loops
# keep every list non-empty -- an empty one makes pyjnius fail with a cryptic
# "IndexError: list index out of range". They are semantically inert: a
# positive-weight self-loop is never on a shortest path.
graph = []
for t in range(len(times)):
    rows, cols = np.nonzero(reversed_sensing[t])
    edges = [[int(i), int(j), 1.0] for i, j in zip(rows, cols)]
    edges += [[i, i, 1.0] for i in range(run.n_agents)]
    graph.append(edges)

script = f"""
signal {{ real x; real y; real theta; real goal; }}
space {{ edges {{ real hop; }} }}
domain boolean;
formula phi = eventually [0.0, {HORIZON}] ( somewhere(hop) [0.0, {float(HOPS)}] (goal > 0.5) );
"""

# --- run the monitor ---------------------------------------------------------
# We reach past the Python wrapper to `monitorToDoubleArrayAdjacencyList`.
# The wrapper's .monitor() calls ...WithPrint instead, which echoes the entire
# input back as Java source (~600 KB per call); this one is the same
# computation without the dump.
component = ScriptLoader.loadFromText(script).getMonitor("phi").scriptComponent
result = np.array(component.monitorToDoubleArrayAdjacencyList(times, graph, times, signal))

# --- the spatio-temporal verdict ---------------------------------------------
# `result` has shape (agents, change_points, 2): MoonLight returns a
# piecewise-constant signal, listing only the instants where a verdict CHANGES,
# on a time grid shared by all agents. Values are +1.0 (true) and -1.0 (false).
#
# Sampling it back onto our 51 timesteps is exact, not an approximation: the
# grid contains every change point, so between two of them the value is
# constant by construction. `searchsorted(..., "right") - 1` picks, for each t,
# the last change point at or before t.
grid = result[0, :, 0]
assert all(np.array_equal(grid, result[i, :, 0]) for i in range(result.shape[0])), \
    "agents do not share one time grid; densify each of them separately"
idx = np.searchsorted(grid, run.times, side="right") - 1
full = result[:, idx, 1] > 0  # (agents, all 51 timesteps)

# --- truncate the tail -------------------------------------------------------
# The monitor is fed the whole trace, and only the OUTPUT is cut here.
#
# `eventually [0, 10]` at time t needs the signal up to t + 10, which does not
# exist past t = 40. MoonLight does not drop those instants: it holds the last
# verdict, so the final 10 columns look like results but are not. Checked
# against a hand-rebuilt formula: up to t = 40 MoonLight matches the full-window
# semantics exactly, past it the two disagree for 9 of the 100 agents.
VALID_UNTIL = len(times) - 1 - int(HORIZON)  # 40
verdict = full[:, : VALID_UNTIL + 1]
valid_times = run.times[: VALID_UNTIL + 1]

print(f"F_[0,{HORIZON:.0f}] ( Somewhere_[0,{HOPS}]^hop goal )   2D run {RUN}\n")
print(f"agents {run.n_agents}, timesteps {len(times)}, sensing edges {sensing.sum()} "
      f"({sensing.sum(axis=(1, 2)).mean():.1f} per step)")
print(f"goal agents: {goal.mean() * 100:.1f}% of (agent, timestep) pairs")
print(f"monitor returned {result.shape[1]} change points; densified to {full.shape}")
print(f"verdict valid on t = 0..{VALID_UNTIL} -> {verdict.shape} "
      f"(last {len(times) - 1 - VALID_UNTIL} timesteps dropped)\n")

print(f"satisfied overall : {verdict.mean() * 100:.1f}% of (agent, timestep) pairs")
print(f"satisfied at t=0  : {verdict[:, 0].sum()}/{run.n_agents} agents")
print("\nagents satisfying the property, per timestep:")
for start in range(0, verdict.shape[1], 17):
    chunk = range(start, min(start + 17, verdict.shape[1]))
    print("  t   " + " ".join(f"{t:>3}" for t in chunk))
    print("  n   " + " ".join(f"{verdict[:, t].sum():>3}" for t in chunk))

print("\nper-agent timelines (T = satisfied), first 10 agents:")
for i in range(10):
    print(f"  agent {i:>2}: {''.join('T' if v else '.' for v in verdict[i])}")

out_dir = Path(__file__).parent / "verdict"
out_dir.mkdir(exist_ok=True)
out = out_dir / f"2d_formula_1_run{RUN}.npz"
np.savez_compressed(out, verdict=verdict, times=valid_times, goal=goal.T[:, : VALID_UNTIL + 1])
print(f"\nsaved {out.relative_to(out_dir.parent)}: verdict (agents, timesteps) boolean, times, goal")
