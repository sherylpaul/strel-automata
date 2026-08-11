# MoonLight baseline

[MoonLight](https://github.com/MoonLightSuite/moonlight) monitors STREL over a
weighted graph, which is what `trajectory_data/` is. It runs here as a second
backend over the same scenarios and specifications:

```shell
python -m bench.run --backend both --out results/
python -m bench.compare --out results/ --spatial
python -m bench.baselines.smoke_moonlight        # is the JVM wired up?
```

The specification is rendered from the same `strel_automata.specs` builders by
`strel_automata.moonlight.to_moonlight`, and the labels come from
`Scenario.make_label_fn`, so neither the formula nor the atoms can drift between
the two backends.

## Setup

MoonLight is a Java tool behind `pyjnius`, so a JVM has to be reachable before it
is imported. Either have a JDK 21+ on the system and `JAVA_HOME` pointing at it
(not at a JRE -- it needs `javac`), or install the `jdk` dependency group, which
ships a runtime inside the virtual environment:

```shell
uv sync --group jdk
```

`bench/baselines/moonlight.py` sets `JAVA_HOME` from `jdk4py` when it is unset,
and raises the heap to 4 GB, both before importing `moonlight`.

## What it can and cannot monitor

`unmonitorable(expr, steps)` refuses a specification up front when MoonLight
cannot conclude anything about it. Being offline it has no end-of-trace
convention, so a formula whose horizon outruns the trace produces an empty signal
and a `NullPointerException` out of the JVM. `phi1_establish_communication` is
unbounded, so it is skipped on a 51-step trace; the automaton returns a verdict
there because it has weak/strong `Next` and an empty-word state.

`to_moonlight` refuses `StrongNext`, `WeakUntil`, `Release` and `StrongRelease`:
MoonLight's script language has one `next` with no strong variant, and no
`surround`.

## Batching

One call yields every location's verdict, so a specification whose labels do not
depend on the ego costs one call for all of them. A marker predicate breaks that
-- its signal differs per ego -- and each ego needs its own call.
`measure_moonlight` detects this by comparing two egos' signals and records it in
the `batched` column, since per-ego times are then a share of a batch rather than
separate measurements.

## Things that will bite you

All of these cost real debugging time.

**The signal must be location-major.** Our arrays are `traj[t, agent, var]`;
MoonLight wants `signal[agent][t][var]`. The wrong layout does not raise -- the
call succeeds and returns meaningless results.

**The result is not one value per timestep.** You get one entry per location, a
piecewise-constant signal holding only the points where the value *changes*. All
locations share one grid containing every change point, so resampling onto your
own timesteps is exact rather than approximate.

**Use `monitorToDoubleArrayAdjacencyList`, not the wrapper's `.monitor()`.** Same
computation, but the wrapper calls a `...WithPrint` method that echoes the entire
input back as Java source, ~600 KB per call. Reach the Java object through
`.scriptComponent`.

**Boolean results are floats, `+1.0` and `-1.0`.** `bool(-1.0)` is `True`, so
never test them with `bool()`; compare with `> 0`.

**A timestep with no edges crashes the binding** with `IndexError`, because
pyjnius infers the Java array type from the first element. The 3D sensing graph is
empty at 47 of its 51 timesteps. A positive-weight self-loop on every node fixes
it and is never on a shortest path.

**The default JVM heap is not enough** for the heavier spatial operators, which
fail with `OutOfMemoryError`.

**In 3D, `G_dist` stores 0 for cross-group pairs**, meaning "not computed", not
"distance zero". Emitting those as edges gives them zero weight and every metric
spatial operator collapses.

## Accuracy

`bench/compare.py` checks both backends against a third opinion: a depth-first
enumeration of simple paths, sharing no code with either monitor. Over 2D and 3D
run 1, the automaton matches that reference exactly on every spatial subformula,
while MoonLight disagrees with it on a small fraction of (location, timestep)
pairs -- both missing satisfied cases and reporting unsatisfied ones. Treat its
verdicts as a cross-check, not an oracle.
