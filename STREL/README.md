# Monitoring the trajectory data with MoonLight (STREL)

[MoonLight](https://github.com/MoonLightSuite/moonlight) monitors **STREL**
(Spatio-Temporal Reach and Escape Logic) properties: STL extended with spatial
operators (`somewhere`, `everywhere`, `reach`, `escape`, `surround`) evaluated
over a weighted graph. That matches the datasets in `trajectory_data/`, which
are exactly a per-agent signal plus one interaction graph per timestep.

Three runnable scripts live here:

* `getting_started.py` — the minimal end-to-end example: load a run, convert it
  to MoonLight's format, evaluate one `somewhere` formula.
* `experiment_2d_formula_1.py` and `experiment_3d_formula_1.py` — evaluate
  `F_[0,10](Somewhere_[0,l]^hop goal)` on run 1 of the 2D and the 3D dataset,
  over the **reversed** sensing graph, and write the per-agent per-timestep
  verdict to `verdict/`. See their docstrings for why the reversal is needed,
  and for the caveats that apply to the numbers.

## Setup

MoonLight is a **Java** tool with a thin Python wrapper (via `pyjnius`), so a
JVM has to be reachable before it can be imported. Two cases:

### You already have a JDK

Check with `java -version`. Anything 21 or newer works. Then just:

```bash
pip install moonlight numpy
```

If the import still fails with `Unable to find javac`, your `JAVA_HOME` is
unset or points at a JRE without the compiler; set it to a real JDK:

```bash
export JAVA_HOME=/usr/lib/jvm/java-21-openjdk    # adjust to your path
```

### You have no Java at all

You do **not** need to install a system JDK or have root. The `jdk4py` package
ships a Java runtime inside your virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
pip install moonlight numpy jdk4py
```

`getting_started.py` picks it up automatically — it sets `JAVA_HOME` from
`jdk4py` when the variable is not already defined. If you write your own
script, do the same **before importing moonlight**:

```python
import os, jdk4py
os.environ.setdefault("JAVA_HOME", str(jdk4py.JAVA_HOME))
import moonlight          # only now
```

Verify the whole stack:

```bash
python STREL/getting_started.py
```

Expected output:

```
agents monitored : 100
agent 0 segments : 44 (for 51 timesteps)
agent 0 first 5  : [[0.0, 1.0], [1.0, 1.0], [2.0, 1.0], [3.0, 1.0], [5.0, 1.0]]
agent 0 at t=0   : True
```

## How the data maps onto the MoonLight API

The spatio-temporal entry point is

```python
monitor(graph_times, graph, signal_times, signal)
```

| Argument | Expected | From our data |
|---|---|---|
| `graph_times` | times at which the graph changes | `run.times` (51 values) |
| `graph` | one edge list per time: `[[src, dst, weight], ...]` | `G_comm`/`G_sense` for the edges, `G_dist` for the weights |
| `signal_times` | times of the signal | `run.times` |
| `signal` | `signal[agent][time][variable]` | `run.traj` **transposed** |

The graph and the signal get separate time axes because a topology can be
sampled at a different rate than the signal; ours share one, so it is passed
twice.

A specification looks like this — the `signal` and `space` blocks must list the
variables in the same order as the arrays you pass:

```
signal { real x; real y; real theta; }
space { edges { real dist; } }
domain boolean;
formula nearby_positive_x = somewhere(dist) [0.0, 7.0] (x > 0.0);
```

Use `domain minmax;` instead of `boolean` for the quantitative semantics, which
returns a robustness value rather than a truth value.

## Things that will bite you

These all cost real debugging time, so they are worth reading once.

**The signal must be location-major.** Our arrays are `traj[t, agent, var]`;
MoonLight wants `signal[agent][t][var]`. The wrong layout does not raise — with
100 agents and 51 timesteps the call succeeds and returns meaningless results.

**The result is not one value per timestep.** You get one entry per agent, each
a piecewise-constant signal holding only the points where the value *changes*:
`[[t, value], ...]` — 27 change points for 51 timesteps in
`experiment_formula_1.py`. There is no API that returns a dense matrix, but the
time grid is shared by all agents and contains every change point, so
resampling it onto your own timesteps is exact rather than approximate. See the
end of `experiment_formula_1.py`.

**Use `monitorToDoubleArrayAdjacencyList`, not the wrapper's `.monitor()`.**
Same computation, same arguments, but the wrapper calls a method named
`...WithPrint` that echoes the entire input back as Java source (~600 KB per
call). Reach the Java object through `.scriptComponent`.

**Boolean results are floats, `+1.0` and `-1.0`.** `bool(-1.0)` is `True`, so
never test them with `bool()`; compare with `> 0`.

**A timestep with no edges crashes the binding** with `IndexError: list index
out of range`, because pyjnius infers the Java array type from the first
element. This happens with the 3D `G_sense`, which is empty at 47 of its 51
timesteps. Adding a self-loop to every node fixes it without changing any
verdict: a positive-weight self-loop is never on a shortest path.

**The default JVM heap is not enough** for the heavier spatial operators, which
fail with `OutOfMemoryError`. Raise it before moonlight is imported:

```python
import jnius_config
jnius_config.add_options("-Xmx4g")
```

**In 3D, `G_dist` stores 0 for cross-group pairs**, meaning "not computed", not
"distance zero". Emitting those as edges gives them zero weight, and every
metric spatial operator collapses. Filter with `G_dist > 0`.

## Cost

On run 1 of the 2D dataset (100 agents, 51 timesteps, ~217 edges per step),
`somewhere` takes about 1.4 s; the 3D dataset is instant. `reach` is
substantially more expensive — expect minutes rather than seconds, and consider
a sparser graph or a shorter horizon. Note that sparsifying changes the
semantics of metric operators: distances are *shortest paths along the edges*,
so removing edges above a threshold makes radii larger than that threshold
incorrect.
