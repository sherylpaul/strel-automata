# STREL Automata

Alternating automata for Spatio-Temporal Reach and Escape Logic (STREL).
A specification is rewritten into an untimed fragment and run
as an alternating automaton whose states are `(subformula, location)` pairs.
States are declared lazily, so only the reachable ones exist,
and the monitor's memory tracks the specification rather than the length of the trace.
The same transition rules give a Boolean verdict or a quantitative robustness,
depending on the algebra.

## Getting Started

```shell
uv sync                  # add --group jdk for the MoonLight baseline
```

```python
import networkx as nx
from logic_asts import parse_expr
from strel_automata import BooleanAlgebra, Monitor, StrelAutomaton

graph = nx.path_graph(3)
nx.set_edge_attributes(graph, 1.0, "dist")

automaton = StrelAutomaton(
    parse_expr("G (a reach[0,2] b)", syntax="strel"),
    BooleanAlgebra(),
    label_fn=lambda g, loc, ap: ap == "a" or loc == 2,
    locations=3,
)
Monitor(automaton).run([graph, graph])      # True
```

Swap `BooleanAlgebra()` for `LatticeAlgebra(MaxMinExtendedReal)`
and a `label_fn` returning margins to get robustness instead.

| Module | |
| --- | --- |
| `algebra.py` | the value domain: Boolean diagrams or lattice polynomials |
| `spltl.py` | STREL to the untimed fragment |
| `spatial.py` | path enumeration for `reach` / `escape` |
| `automaton.py` | the transition relation |
| `monitor.py` | folding a trace |
| `specs.py` | the benchmark specifications |
| `data.py` | `trajectory_data/` as per-timestep graphs |
| `moonlight.py` | rendering a specification as a MoonLight script |

## Experiments

```shell
python -m bench.run --out results/                   # per-step latency, |Q|, paths
python -m bench.run --suite sweep --out results/     # horizon, hop bound, |L|
python -m bench.run --backend both --out results/    # add the MoonLight baseline
python -m bench.compare --out results/               # backend agreement summary
```

The datasets are regenerable, and the defaults reproduce the committed files exactly:

```shell
python -m bench.generate --dim 2D --out trajectory_data
python -m bench.generate --dim 3D --out trajectory_data
```

`runs.csv` holds one row per scenario x specification x ego x backend;
`--emit-steps` adds a row per timestep.
See `bench/README.md` for the columns, the timing method,
which column supports which claim in the paper, and what not to report;
`bench/baselines/README.md` for the MoonLight setup;
and `docs/specifications.rst` for benchmark-spec semantics notes.
