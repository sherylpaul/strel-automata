Benchmark Notes
===============

This page describes the benchmark harness and datasets as they exist in the
repository today. It is meant to be read on its own, without referring to local
scratch directories or external writeups.


Repository Layout
-----------------

The benchmark entry points live under ``bench/``:

* ``bench.run`` measures monitor latency, state growth, path enumeration, and
  refusals.
* ``bench.compare`` summarizes agreement between automaton and MoonLight runs
  recorded in ``runs.csv``.
* ``bench.generate`` regenerates the synthetic ``2D`` and ``3D`` datasets.
* ``bench.dataset_stats`` summarizes the committed datasets in
  ``trajectory_data/STATISTICS.rst``.
* ``bench.swarmlab`` converts raw SwarmLab simulator output into the committed
  ``trajectory_data/swarmlab`` format.

The checked-in datasets are under ``trajectory_data/``:

* ``2D/``: 100 synthetic runs, each with 100 agents and 501 timesteps.
* ``3D/``: 100 synthetic runs, each with 30 agents and 501 timesteps.
* ``swarmlab/``: 5 converted map-based runs with 601 to 801 timesteps.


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

The standard entry points are:

.. code-block:: shell

   python -m bench.run --out results/
   python -m bench.run --suite sweep --out results/
   python -m bench.run --backend both --out results/
   python -m bench.compare --out results/

For the broader experiment sweep used by the repository maintainers, run:

.. code-block:: shell

   OUT=results/full ./run_paper_experiments.sh

This is the checked-in batch runner for the full benchmark matrix. Setting
``OUT`` keeps the generated outputs in a repository-neutral location.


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
