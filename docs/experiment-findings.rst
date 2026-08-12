Experiment Findings
===================

This page summarizes what the checked-in experiment harness is designed to show
and how to reproduce those measurements locally. The generated CSV and JSON
outputs are not checked in, so the results below are stated as stable trends
rather than as archival tables.


What The Experiments Cover
--------------------------

The repository contains three benchmark families:

* the main synthetic suite over the ``2D`` and ``3D`` datasets;
* a SwarmLab suite over the five converted maps in
  ``trajectory_data/swarmlab``;
* a sweep suite that varies temporal horizon, hop bound, and effective location
  count.

Across those suites, the harness measures:

* end-to-end monitor cost per step and per trace;
* lazy automaton state growth against the static bound;
* path enumeration volume for spatial operators;
* Boolean agreement with an independent evaluator;
* agreement with the MoonLight baseline where that comparison is enabled;
* path-budget refusals for cases where exhaustive enumeration becomes too
  expensive.


Observed Trends
---------------

The maintained experiments support the following conclusions.

Correctness
-----------

The strongest correctness check in this repository is the independent evaluator
used by ``bench.compare --spatial``. It checks each instantaneous spatial
subformula directly on the graph rather than by replaying the automaton logic.

In the maintained runs, that check is intended to be the primary source of truth:

* the automaton and the independent evaluator agree on the Boolean spatial
  fragment;
* the same comparison can be run under the lattice algebra, with tolerance on
  robustness values instead of simple sign agreement;
* MoonLight disagreement should be read as a backend comparison, not as the
  main validation source.

The disagreements that do appear against MoonLight are concentrated in formulas
that combine spatial routing with positive lower bounds or long temporal
structure.


Boolean Versus Lattice Cost
---------------------------

The benchmark is set up to expose a genuine algorithmic difference between the
two algebras.

* Under the Boolean algebra, ``Escape`` often settles on the first witness path
  after pruning, so some specifications behave close to graph reachability.
* Under the lattice algebra, robustness aggregation rarely short-circuits, so
  the same specification can enumerate many more paths.
* ``surround`` is the clearest stress case and is the configuration most likely
  to hit a path budget in quantitative runs.

This is why the benchmark records both latency and raw path counts. On these
workloads, state growth alone does not explain the expensive cases.


State Growth
------------

The automaton is constructed lazily, and the declared state count stays well
below the static bound in ordinary runs. The sweep suite shows that bounded
temporal operators are the most direct driver of state growth: increasing the
time horizon increases the number of unrolled temporal states even when the
spatial workload stays similar.

The practical reading is:

* sparse graph structure tends to cap spatial work for many specifications;
* long bounded temporal horizons still grow the automaton in a predictable way;
* runtime can rise sharply even when the path count is flat, because the monitor
  is traversing a larger time-unrolled structure.


MoonLight Comparison
--------------------

The repository can compare against MoonLight through ``--backend both`` and
``bench.compare``. The expected pattern is mixed rather than absolute:

* the automaton is substantially faster on several spatially heavy
  specifications;
* MoonLight can be competitive or faster on some temporally dominated cases;
* per-ego MoonLight timings need care because some evaluations are batched and a
  single call is divided across several egos.

The point of the comparison is therefore not "one backend always wins", but to
identify which specifications favor online incremental monitoring and which are
better served by a batched offline evaluator.


SwarmLab
--------

The SwarmLab suite is small but structurally different from the synthetic data:

* only five maps are present, but their sizes vary from 6 to 21 locations;
* the topology changes slowly relative to the synthetic suites;
* ``phi1_establish_communication`` is much more expensive than
  ``phi2_reach_avoid`` on the same traces because the former carries substantial
  temporal structure.

The checked-in SwarmLab data should be treated as the canonical repository
artifact. Reproducing the conversion from simulator output is supported, but not
required in order to rerun the benchmark suite.


How To Reproduce
----------------

Set up the environment:

.. code-block:: shell

   uv sync
   uv sync --group jdk

Run the default automaton benchmark:

.. code-block:: shell

   python -m bench.run --out results/

Run the sweep suite:

.. code-block:: shell

   python -m bench.run --suite sweep --out results/sweep

Run the MoonLight comparison:

.. code-block:: shell

   python -m bench.run --backend both --out results/moonlight
   python -m bench.compare --out results/moonlight --spatial

Run quantitative monitoring:

.. code-block:: shell

   python -m bench.run --algebra lattice --path-budget 200000 --out results/lattice
   python -m bench.compare --algebra lattice --out results/lattice --spatial

Run the SwarmLab suite:

.. code-block:: shell

   python -m bench.run --suite swarmlab --runs 1-5 --all-egos --out results/swarmlab

Run the full batch script:

.. code-block:: shell

   ./run_paper_experiments.sh

That script is the maintained way to generate the full matrix of automaton,
MoonLight, lattice, sweep, density, and SwarmLab runs in one pass.


Reading The Outputs
-------------------

``bench.run`` writes:

* ``runs.csv``: one row per scenario, specification, ego, and backend;
* ``summary.json``: the same run records plus environment metadata;
* ``steps.csv`` when ``--emit-steps`` is enabled.

The columns to look at first are:

* ``mean_nanos`` and ``total_nanos`` for runtime;
* ``states_declared`` and ``state_bound`` for automaton size;
* ``paths``, ``reach_calls``, and ``escape_calls`` for spatial work;
* ``outcome`` and ``path_budget`` for refusals;
* ``backend`` and ``batched`` when comparing to MoonLight.

``bench.compare`` prints agreement summaries. For repository maintenance, the
independent spatial check is the key regression test.


Practical Reproduction Settings
-------------------------------

The following settings match the broad experiment configuration used by the
batch runner:

.. code-block:: shell

   python -m bench.run --runs 1-100 --egos 5 --path-budget 200000 --out results/main
   python -m bench.run --runs 1-100 --egos 5 --backend both --out results/moonlight
   python -m bench.run --runs 1-100 --egos 5 --algebra lattice --path-budget 200000 --out results/lattice

Use ``--emit-steps`` when you want per-timestep latency and diagram-growth data.
Use ``--all-egos`` for the five SwarmLab maps, since those suites are small
enough that monitoring every drone ego is practical.
