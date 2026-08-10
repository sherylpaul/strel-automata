"""Monitor a STREL `somewhere` formula on run 1 with MoonLight.

    python STREL/getting_started.py

See README.md in this folder for the JVM setup this needs.
"""

import os

# --- JVM setup: must happen BEFORE importing moonlight ----------------------
# MoonLight is a Java tool, so it needs a JVM. jdk4py ships one inside the venv.
if "JAVA_HOME" not in os.environ:
    import jdk4py

    os.environ["JAVA_HOME"] = str(jdk4py.JAVA_HOME)

import numpy as np
from moonlight import ScriptLoader

from load_run import load_run

run = load_run(1, "2D")  # 100 agents, 51 timesteps, state [x, y, theta]

# --- 1. the signal ----------------------------------------------------------
# Our array is time-major: traj[t, agent, variable].
# MoonLight wants it location-major: signal[agent][t][variable].
# Forgetting this transpose does not raise an error, it just monitors nonsense.
signal = np.transpose(run.traj, (1, 0, 2)).tolist()

# --- 2. the space -----------------------------------------------------------
# MoonLight represents space as a weighted graph given as one edge list per
# timestep:  graph[t] = [[src, dst, weight], ...]
# We use the communication graph for the edges and G_dist for the weights.
graph = []
for t in range(len(run.times)):
    rows, cols = np.nonzero(run.G_comm[t])
    graph.append([[int(i), int(j), float(run.G_dist[t, i, j])] for i, j in zip(rows, cols)])

# --- 3. the specification ---------------------------------------------------
# signal { } declares the variables, in the same order as our columns.
# space  { } declares the edge attributes, in the same order we emit them.
# The formula reads: "some agent within distance 7 of me has x > 0".
script = """
signal { real x; real y; real theta; }
space { edges { real dist; } }
domain boolean;
formula nearby_positive_x = somewhere(dist) [0.0, 7.0] (x > 0.0);
"""

monitor = ScriptLoader.loadFromText(script).getMonitor("nearby_positive_x")

# --- 4. run it --------------------------------------------------------------
# monitor(graph_times, graph, signal_times, signal): the graph and the signal
# have separate time axes; ours is the same, so we pass it twice.
times = run.times.tolist()

# We call the Java method directly instead of monitor.monitor(): the wrapper
# uses a variant named ...WithPrint, which echoes the whole input back as Java
# source (~600 KB) every time you run it.
result = monitor.scriptComponent.monitorToDoubleArrayAdjacencyList(times, graph, times, signal)

# --- 5. read the result -----------------------------------------------------
# One entry per agent, each a piecewise-constant signal listing only the points
# where the truth value CHANGES: [[t, value], ...] -- not one row per timestep.
# In the boolean domain the values are floats: +1.0 is true, -1.0 is false.
agent0 = np.array(result[0])
print(f"agents monitored : {len(result)}")
print(f"agent 0 segments : {agent0.shape[0]} (for {len(times)} timesteps)")
print(f"agent 0 first 5  : {agent0[:5].tolist()}")
print(f"agent 0 at t=0   : {agent0[0, 1] > 0}")
