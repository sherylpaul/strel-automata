Benchmark Notes
===============

This page describes the benchmark harness and datasets as they exist in the
repository today. It is meant to be read on its own, without referring to local
scratch directories or external writeups.


Repository Layout
-----------------

The benchmark entry points live under ``bench/``:

* ``bench.run`` executes one benchmark shard and writes ``runs.csv``,
  ``summary.json``, and optionally ``steps.csv``.
* ``bench.merge`` merges a family from one or more raw shard directories into a
  single output directory.
* ``bench.compare`` summarizes agreement between automaton and MoonLight on a
  merged comparison-family ``runs.csv``.
* ``bench.generate`` regenerates the synthetic ``2D`` and ``3D`` datasets.
* ``bench.dataset_stats`` summarizes the committed datasets in
  ``trajectory_data/STATISTICS.rst``.
* ``bench.swarmlab`` converts raw SwarmLab simulator output into the committed
  ``trajectory_data/swarmlab`` format.

The checked-in datasets are under ``trajectory_data/``:

* ``2D/``: 100 synthetic runs, each with 100 agents and 501 timesteps.
* ``3D/``: 100 synthetic runs, each with 30 agents and 501 timesteps.
* ``swarmlab/``: 5 converted map-based runs with 601 to 801 timesteps.

The maintained paper scripts are:

* ``run_paper_experiments.sh``: populate ``results/paper/raw/``, merge into
  ``results/paper/{compare,complexity}/``, and rebuild ``REPORT.txt``.
* ``run_paper_postprocess.sh``: rebuild the merged family outputs and report
  from an existing ``results/paper/raw/`` tree.


Synthetic Datasets
------------------

The synthetic datasets store trajectories only. Graphs are rebuilt from
``config.json`` at load time by ``bench.generate.derive_graphs`` and
``bench.scenarios.trajectory_scenario``.

That design is deliberate:

* the trajectories are the primary artifact;
* adjacency matrices are a pure function of the trajectories and generation
  parameters;
* not storing derived graphs keeps the checked-in dataset size manageable.

The current checked-in parameters are:

=====================  =========================  =========================
Parameter              ``2D``                     ``3D``
=====================  =========================  =========================
Runs                   100                        100
Horizon                500                        500
Agents                 100                        30
Sensing threshold      20.0                       20.0
Communication          28.0                       33.0
Stored graphs          derived at load time       derived at load time
=====================  =========================  =========================

In ``2D``, the sensing graph is directed and depends on both distance and field
of view. In ``3D``, sensing is within-group only, while communication is
cross-group.


Experiment Structure
--------------------

The maintained experiment layout is split into two grids.

The comparison grid is explicit over:

* suite ``in {2D, 3D, swarmlab}``;
* algebra ``in {boolean, lattice}``;
* tool ``in {automaton, moonlight}``;
* specification.

Those families are merged under ``results/paper/compare/<suite>/<algebra>/<spec>/``.
Each family is built from raw shard outputs under
``results/paper/raw/compare/.../<tool>/``.

The complexity grid is automaton-only and split into named families:

* ``horizon``: temporal horizon sweep for ``establish_comms``;
* ``hop-location``: hop bound and location-count sweep for
  ``reachable_from_goal`` variants;
* ``density``: regenerated ``2D`` traces across sensing radii;
* ``per-step``: dedicated runs with ``--emit-steps``.

Those families are merged under ``results/paper/complexity/``. The removed
labels ``main`` and ``sweep`` are not part of the current structure, and
``both`` is not an analysis axis.


Current Dataset Characteristics
-------------------------------

``trajectory_data/STATISTICS.rst`` is generated from the committed data and is
the canonical source for the current graph statistics. As of August 17, 2026,
the headline figures are:

* ``2D``: mean sensing out-degree about 1.5, largest weakly connected component
  about 30 of 100 agents, and about half of locations isolated at any instant.
* ``3D``: mean sensing out-degree about 1.8, largest component about 9 of 30
  agents, and roughly 30% of locations isolated at any instant.
* ``swarmlab``: 5 maps ranging from 6 to 21 locations, with sparse maps at one
  end and a dense 21-location map at the other.

The practical consequence is that the synthetic suites are dynamic but sparse.
Spatial operators are exercised regularly, but large parts of the graph remain
disconnected, especially in ``2D``.

Each ``runs.csv`` row now repeats a cheap summary of the underlying trace:

* ``mean_edges``: mean directed edge count over the trace;
* ``p95_edges``: 95th percentile directed edge count over timesteps;
* ``edge_churn_rate``: mean edge insertions plus deletions per timestep;
* ``mean_out_degree``: mean directed out-degree over timesteps;
* ``p95_two_hop_neighborhood``: 95th percentile size of the directed two-hop
  neighborhood over all timestep/location pairs.

These are scenario-derived rather than monitor-derived, so they should agree
exactly across the automaton and MoonLight rows for the same scenario.


SwarmLab Data In Tree
---------------------

The repository ships converted SwarmLab archives in
``trajectory_data/swarmlab``. These runs are already in the format consumed by
``bench.scenarios.swarmlab_scenario`` and ``bench.run``.

Each map includes:

* ``traj_k.npz`` with positions over time;
* ``graph_k.npz`` with ``G_dist``, ``G_sense``, and ``G_comm``;
* ``map_k.json`` describing the goal, building geometry, and station counts.

The benchmark treats stations as the leading locations in the trace, followed by
drones. Only drones are monitored as egos in the SwarmLab suite.


Escape Pruning
--------------

The current ``Escape`` implementation prunes the search to the subgraph induced
by the operator argument. Locations that already contribute the inner-fold
annihilator are removed before enumeration.

This matters because:

* in the Boolean algebra, the pruned search often collapses to a reachability
  question, since the first witness path is enough;
* in the lattice algebra, robustness values usually prevent that early
  short-circuit, so enumeration can still be exponential in the size of the
  induced subgraph.

The benchmark records this distinction through ``paths`` and ``outcome`` in
``runs.csv``.

The intended reading is now split cleanly:

* scenario hardness from ``locations``, ``mean_edges``, ``p95_edges``,
  ``edge_churn_rate``, ``mean_out_degree``, and
  ``p95_two_hop_neighborhood``;
* monitor work from ``states_declared``, ``peak_nodes``, ``final_nodes``,
  ``reach_calls``, ``escape_calls``, ``paths``, and refusals.


Quantitative Monitoring
-----------------------

``bench.run`` supports both algebras:

* Boolean verdicts with the default ``--algebra boolean``.
* Max-min robustness with ``--algebra lattice``.

Under the lattice algebra:

* ``goal`` and ``obstacle`` are signed margins in position units;
* marker predicates such as ``drone`` and ``groundstation`` use infinite bounds;
* ``robustness`` is recorded in ``runs.csv`` when a run completes.

MoonLight requires finite inputs, so marker predicates are clamped to a large
sentinel before comparison.

Agreement reports therefore need to be read in two layers:

* exact equality for Boolean verdicts;
* tolerance-based equality for lattice robustness, with sign agreement as a
  separate diagnostic when exact equality fails systematically.

``peak_rss_bytes`` remains a process-wide high-water mark, not a clean monitor
memory metric. It should not be promoted into the headline findings.


Reproducing The Datasets
------------------------

Regenerate the synthetic datasets with the checked-in defaults:

.. code-block:: shell

   python -m bench.generate --dim 2D --out trajectory_data
   python -m bench.generate --dim 3D --out trajectory_data

Recompute the dataset summary:

.. code-block:: shell

   python -m bench.dataset_stats > trajectory_data/STATISTICS.rst

Convert raw SwarmLab simulator output, if you have it locally already:

.. code-block:: shell

   python -m bench.swarmlab --results /path/to/simulator/output --out trajectory_data/swarmlab

The repository does not require the simulator output in order to run the
benchmarks, since the converted SwarmLab archives are already checked in.


Reproducing The Benchmark Harness
---------------------------------

Single-shard runs use ``bench.run`` directly:

.. code-block:: shell

   python -m bench.run --suite 2D --out results/shard
   python -m bench.run --suite 3D --specs mutual_reach --out results/shard
   python -m bench.run --suite swarmlab --runs 1-5 --all-egos --out results/shard
   python -m bench.run --suite horizon --runs 1 --egos 5 --out results/shard
   python -m bench.run --suite hop-location --runs 1 --egos 5 --out results/shard

The current ``bench.run`` suites are:

* ``2D``;
* ``3D``;
* ``swarmlab``;
* ``horizon``;
* ``hop-location``.

Useful filters are:

* ``--specs``: comma-separated specification names within the selected suite;
* ``--scenarios``: comma-separated scenario names within the selected suite;
* ``--runs`` or ``--run``: run selection;
* ``--algebra {boolean,lattice}``;
* ``--backend {automaton,moonlight,both}``;
* ``--emit-steps`` for per-timestep rows.

The paper runner shards the tool axis explicitly. In the paper layout, use
separate ``automaton`` and ``moonlight`` raw output directories and merge them
later. ``--backend both`` remains a convenience mode for ad hoc local runs, but
it is not the reporting axis in ``results/paper/``.

Family merging and comparison are separate steps:

.. code-block:: shell

   python -m bench.merge --out results/family --label "compare / 2D / boolean / mutual_reach" \
       --inputs results/raw/compare/2D/boolean/mutual_reach/automaton \
       results/raw/compare/2D/boolean/mutual_reach/moonlight
   python -m bench.compare --out results/family

The second command is meaningful only for merged comparison families that
contain both backends.

The primary output columns to read are:

* scenario descriptors: ``locations``, ``mean_edges``, ``p95_edges``,
  ``edge_churn_rate``, ``mean_out_degree``, ``p95_two_hop_neighborhood``;
* latency: ``mean_nanos``, ``p50_nanos``, ``p95_nanos``, ``p99_nanos``,
  ``total_nanos``;
* automaton size: ``states_declared`` and the static bound ``state_bound``;
* symbolic state: ``peak_nodes``, ``final_nodes``, ``peak_pending``;
* path work: ``paths``, ``reach_calls``, ``escape_calls``;
* refusal and comparison metadata: ``outcome``, ``path_budget``, ``backend``,
  ``batched``, ``robustness``, ``verdict``.

``state_bound`` is the syntactic bound ``2|L||phi|``. It is not a measured
"before pruning" automaton size.

For the broader experiment sweep used by the repository maintainers, run:

.. code-block:: shell

   OUT=results/full ./run_paper_experiments.sh

To rebuild only the merged family outputs and ``REPORT.txt`` from existing raw
data:

.. code-block:: shell

   OUT=results/full ./run_paper_postprocess.sh


Known Caveats
-------------

* The synthetic datasets are intentionally sparse, so some specifications spend
  much of their time on disconnected graphs rather than rich neighborhoods.
* ``bench.compare`` is a backend agreement report, not a correctness oracle.
  The benchmark-specific semantics differences behind that comparison are
  documented in ``specifications.rst``.
* ``phi2_reach_avoid`` is especially strict on SwarmLab because it demands
  continued connectivity to a ground station within a hop bound.
* Refusals under a path budget are meaningful results, not crashes: they mark
  the point where path enumeration stops being viable for that scenario and
  specification.
* MoonLight per-ego timings are not independent measurements when ``batched`` is
  true. They are one offline call divided across the egos.
* The ``per-step`` family is the only maintained place where ``steps.csv`` is
  part of the paper pipeline. Other families focus on per-run summaries.
