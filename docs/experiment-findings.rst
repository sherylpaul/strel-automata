Experiment Findings
===================

This page summarizes the current data under ``results/paper/``. Unless noted
otherwise, every number below is a median over the merged ``runs.csv`` for the
named family.

The findings are organized around four kinds of measurement that the current
pipeline actually records cleanly:

* scenario descriptors such as ``|L|``, edge count, churn, and two-hop reach;
* automaton size via ``states_declared`` rather than an invented pre-pruning
  machine size;
* latency via ``p50/p95/p99`` and trace totals;
* symbolic and spatial work via ``peak_nodes``, ``paths``, and refusals.

``peak_rss_bytes`` is intentionally not a headline metric here. It is a
process-wide high-water mark, not a clean monitor memory measurement.

The recorded run used:

* synthetic comparison runs: ``2D`` and ``3D``, runs ``1-100``, ``5`` egos per
  scenario, ``501`` steps, path budget ``200000``;
* SwarmLab comparison runs: maps ``1-5``, all drone egos;
* complexity runs: the named families under ``results/paper/complexity``;
* Python ``3.12.13``, numpy ``2.5.2``, commit ``aed8870``, on a 56-core Linux
  host with ``JOBS=28`` and BLAS pinned to one thread.


What The Experiments Cover
--------------------------

The paper runner now has two explicit grids.

The comparison grid is over:

* suite ``in {2D, 3D, swarmlab}``;
* algebra ``in {boolean, lattice}``;
* tool ``in {automaton, moonlight}``;
* specification.

Those merged outputs live under ``results/paper/compare/``. The raw shard
outputs used to build them live under ``results/paper/raw/compare/``.

The complexity grid is automaton-only and split into named families:

* ``horizon``;
* ``hop-location``;
* ``density``;
* ``per-step``.

Those merged outputs live under ``results/paper/complexity/``. The old
``main`` and ``sweep`` labels are gone, and ``both`` is not a reporting axis.


Scenario Descriptors
--------------------

The scenario columns are the first thing to read before interpreting monitor
cost. ``|L|`` comes directly from the run rows; edge and neighborhood structure
come from the committed dataset statistics today and from the per-run scenario
summary fields on newly generated outputs.

For the current paper datasets:

* ``2D`` has ``|L| = 100``, mean out-degree ``1.48``, and effectively full-step
  churn across the trace.
* ``3D`` has ``|L| = 30``, mean out-degree ``1.79``, and the same near-total
  churn.
* SwarmLab maps range from ``|L| = 6`` to ``21`` and from mean out-degree
  ``0.28`` to ``6.95``.

That already explains part of the cost story: the synthetic suites are sparse
but constantly changing, while SwarmLab is usually sparse and slow-moving except
for dense map 3.


Baseline Agreement
------------------

There is no internal oracle. MoonLight is the only reference, and
``bench.compare`` pairs the two backends by ``(scenario, spec, ego)``. Boolean
runs are compared on the verdict. Lattice runs are compared on robustness with
absolute tolerance ``1e-6``. Refused automaton runs are excluded because they
report a bound rather than a value.

Boolean agreement on the synthetic suite is 4823/5000 ego comparisons
(96.46%), with 117 of the 1000 ``(scenario, spec)`` pairs disagreeing
somewhere:

===========================  ==============  ========================
Specification                Ego agreement   Pairs with a mismatch
===========================  ==============  ========================
``phi2_reach_avoid``         1000/1000       0/200
``escape_cluster``           1000/1000       0/200
``surround``                 1000/1000       0/200
``reachable_from_goal``      975/1000        24/200
``mutual_reach``             848/1000        93/200
===========================  ==============  ========================

``phi1_establish_communication`` agrees on 999/1000: exact on ``2D`` and
499/500 on ``3D``. On SwarmLab, Boolean agreement is 78/86. The
``phi2_reach_avoid`` runs agree exactly, and every mismatch is
``phi1_establish_communication`` on maps 3 and 5.

The mismatches therefore sit exactly where ``specifications.rst`` predicts
them: the ``somewhere[1,...]`` family, whose derived behavior is
cycle-sensitive. The families that avoid a positive lower bound on ``reach``
agree exactly.

Lattice agreement within tolerance is 0/4284 on the synthetic suites and 0/86
on SwarmLab. That is the real result, and the old text claiming otherwise was
wrong. The useful signal is the sign:

* ``escape_cluster``: 1000/1000 sign agreement;
* ``surround``: 285/285 sign agreement on the comparable rows;
* ``phi2_reach_avoid``: 992/1000 sign agreement;
* ``reachable_from_goal``: 972/1000 sign agreement;
* ``mutual_reach``: 898/1000 sign agreement;
* SwarmLab: 78/86 sign agreement for ``phi1_establish_communication`` and
  43/43 for ``phi2_reach_avoid``.

Most quantitative mismatches are a fixed offset rather than a path-aggregation
difference. In particular, the absolute difference is exactly ``0.5`` on
981/1000 ``phi2_reach_avoid`` comparisons, 270/1000
``reachable_from_goal`` comparisons, 397/1000 ``mutual_reach`` comparisons,
and 282/285 comparable ``surround`` rows.

``surround`` is compared on only 285 of 1000 egos under the lattice algebra;
the other 715 exceeded the path budget and are excluded.


Latency Against MoonLight
-------------------------

Median seconds per step, Boolean algebra:

================================  ===========  ===========  ========
Suite / specification             Automaton    MoonLight    Ratio
================================  ===========  ===========  ========
``2D / surround``                 1.51e-06     4.74e-04     314x
``2D / reachable_from_goal``      2.63e-06     4.17e-03     1587x
``2D / phi2_reach_avoid``         1.72e-06     5.15e-04     299x
``2D / escape_cluster``           3.89e-06     1.34e-04     34x
``2D / mutual_reach``             2.49e-05     3.48e-02     1398x
``2D / phi1_establish_...``       8.40e-03     7.82e-03     0.93x
``3D / surround``                 1.14e-06     8.58e-05     75x
``3D / reachable_from_goal``      1.53e-06     1.65e-04     108x
``3D / phi2_reach_avoid``         2.01e-06     1.32e-04     66x
``3D / escape_cluster``           1.62e-06     5.03e-05     31x
``3D / mutual_reach``             2.70e-06     1.46e-03     538x
``3D / phi1_establish_...``       7.56e-03     4.00e-04     0.05x
================================  ===========  ===========  ========

The split is sharp and consistent:

* on the five cheaper synthetic specifications, the automaton is tens to more
  than a thousand times faster than MoonLight;
* on ``phi1_establish_communication``, the automaton is slightly slower on
  ``2D`` and much slower on ``3D``;
* on SwarmLab, the automaton wins on ``phi2_reach_avoid`` and loses heavily on
  ``phi1_establish_communication``.

SwarmLab medians:

================================  ===========  ===========  ========
Suite / specification             Automaton    MoonLight    Ratio
================================  ===========  ===========  ========
``swarmlab / phi2_reach_avoid``   7.53e-07     2.64e-05     35x
``swarmlab / phi1_establish_...`` 2.05e-03     5.39e-05     0.03x
================================  ===========  ===========  ========

Two caveats apply to the MoonLight column. First, MoonLight evaluates the whole
trace offline; its per-step figure is that total divided by the step count, so
it is amortized throughput, not online latency, and it cannot produce a verdict
prefix at all. Second, MoonLight evaluates all egos in a single call whenever
the formula is not ego-dependent, and the harness divides that call across the
egos. Only ``mutual_reach`` is genuinely per-ego.


Path Work, Tail Latency, And Refusals
-------------------------------------

The algebra decides whether spatial search short-circuits. Median automaton
cost on ``2D``:

================================  ===========  =======  ===========  ======  =======
Specification                     Bool s/step  Paths    Latt s/step  Paths   Refused
================================  ===========  =======  ===========  ======  =======
``escape_cluster``                3.89e-06     4        4.50e-06     4       0/500
``surround``                      1.51e-06     1        1.42e-03     41455   416/500
``phi2_reach_avoid``              1.72e-06     9        2.08e-05     14      0/500
``reachable_from_goal``           2.63e-06     14.5     1.09e-05     145     0/500
``mutual_reach``                  2.49e-05     328.5    6.10e-05     1039    0/500
``phi1_establish_communication``  8.40e-03     801      8.41e-03     801     0/500
================================  ===========  =======  ===========  ======  =======

Under the Boolean algebra ``surround`` settles on a single witness path. Under
the lattice algebra it does not short-circuit at all. On ``2D``, 416/500 egos
refuse and the comparable rows already have median cost ``1.42e-03`` s/step and
``41455`` paths. On ``3D``, 299/500 egos refuse and the comparable rows reach
``1.01e-02`` s/step and ``409672`` paths.

``phi1_establish_communication`` costs the same in both algebras: its cost is
temporal unrolling, not spatial enumeration. ``escape_cluster`` is likewise
unchanged, because its result saturates.


Automaton Size And Symbolic State
---------------------------------

The lazily declared state count is fixed per specification and independent of
the location count, while the static bound scales with it:

* ``escape_cluster``, ``surround``: 1 state, bound 1000 to 2600 at 100
  locations;
* ``phi2_reach_avoid``: 3 states, bound 1800;
* ``reachable_from_goal``, ``mutual_reach``: 12 states, bound 4200 to 5200;
* ``phi1_establish_communication``: 102 states, bound 41000.

The ``horizon`` family isolates the temporal effect. Varying the bounded
horizon of ``establish_comms`` on ``2D_run1``:

========  ======  =====  =========
Horizon   States  Paths  s/step
========  ======  =====  =========
1         3       46     6.93e-06
5         7       178    4.19e-05
10        12      814    3.32e-04
25        27      814    9.96e-04
50        52      814    3.08e-03
100       102     814    1.00e-02
========  ======  =====  =========

Beyond horizon 10 the path count is flat for a fixed ego and run, but the cost
keeps growing with the unrolled temporal state. The new run schema should be
read here as ``states_declared`` plus ``peak_nodes``: the first is the reached
automaton size, the second the peak symbolic state carried by the monitor.

The ``hop-location`` family holds the specification shape fixed and varies hop
bound together with location count on the restricted ``2D`` traces. The state
count stays at 12 throughout. Under the Boolean algebra, median step time stays
between ``1.43e-06`` and ``3.50e-06`` across ``L in {10,25,50,100}`` and
``hops in {2,...,6}``. Under the lattice algebra, the same family grows from
``6`` to ``807`` median paths and from ``3.16e-06`` to ``4.47e-05`` s/step at
``2D_L100`` as the hop bound rises from 2 to 6.


Scenario Complexity And Density
-------------------------------

The density sweep regenerates the 2D dataset at sensing radii 5 through 30.
The current merged outputs are scenario-indexed rather than radius-indexed, but
the trend is still clear from the raw shards and the merged medians.

Under the Boolean algebra, every specification remains cheap across the radius
range. ``surround`` stays around ``1e-06`` s/step, ``phi2_reach_avoid`` around
``1e-06`` to ``3e-06``, and ``mutual_reach`` stays in the low ``1e-05`` range.

Under the lattice algebra, density is where the path explosion shows up:

* ``mutual_reach`` rises from hundreds of median paths and about
  ``2e-05``-``4e-05`` s/step on the sampled runs;
* ``surround`` already refuses 71/150 rows in the merged family and the
  comparable rows have medians around ``1.5e3`` to ``3.0e3`` paths and
  ``2.7e-04`` to ``3.0e-04`` s/step on the sampled runs.

This family is the clearest current demonstration that quantitative monitoring
fails because of spatial path growth, not because of automaton size. For reruns
with the current schema, the relevant columns are not just ``paths`` and
refusals but also ``mean_edges``, ``p95_edges``, and
``p95_two_hop_neighborhood``.


SwarmLab
--------

The five maps have 6 to 21 locations and 601 to 801 steps. Their topology
changes tens of times over a whole flight rather than at every step, so the
relevant descriptors are ``|L|``, mean out-degree, and the much lower churn
than on the synthetic suites. Median automaton step times by map:

=====  =========  =========  =========  =========
Map    Locations  Steps      phi2       phi1
=====  =========  =========  =========  =========
1      15         601        1.71e-06   2.10e-03
2      17         601        1.33e-06   2.43e-03
3      21         801        7.58e-07   7.75e-03
4      6          601        8.09e-07   1.72e-03
5      10         751        7.66e-07   1.53e-03
=====  =========  =========  =========  =========

``phi1_establish_communication`` costs three to four orders of magnitude more
than ``phi2_reach_avoid`` on the same traces, again from temporal structure.
Map 3 is the outlier because it is the only dense map (mean out-degree 6.95
against 0.28 to 0.92 elsewhere). The merged ``per-step`` family also shows that
Map 3 is the only SwarmLab case with a nonzero median path count for
``phi1_establish_communication``: ``1433`` against ``0`` on the others.
Boolean and lattice medians are nearly identical on these traces, so the
quantitative semantics cost almost nothing extra at this scale.


How To Reproduce
----------------

Set up the environment:

.. code-block:: shell

   uv sync
   uv sync --group jdk

Regenerate everything on this page:

.. code-block:: shell

   ./run_paper_experiments.sh

That script writes raw shard outputs under ``results/paper/raw/``, merged
family outputs under ``results/paper/{compare,complexity}/``, family manifests
under ``results/paper/.families/``, and a stitched report in
``results/paper/REPORT.txt``. ``JOBS``, ``RUNS``, ``EGOS``, ``BUDGET``, and
``STEPS`` are environment overrides.

To rebuild only the merged family outputs and report from existing raw data:

.. code-block:: shell

   ./run_paper_postprocess.sh

Individual stages, matching the recorded configuration:

.. code-block:: shell

   python -m bench.run --suite 2D --runs 1-100 --egos 5 \
       --specs mutual_reach --backend automaton --path-budget 200000 \
       --out results/paper/raw/compare/2D/boolean/mutual_reach/automaton
   python -m bench.run --suite 2D --runs 1-100 --egos 5 \
       --specs mutual_reach --backend moonlight --moonlight-timeout 300 \
       --path-budget 200000 \
       --out results/paper/raw/compare/2D/boolean/mutual_reach/moonlight
   python -m bench.run --suite swarmlab --runs 1-5 --all-egos \
       --specs phi1_establish_communication --backend automaton \
       --path-budget 200000 \
       --out results/paper/raw/compare/swarmlab/boolean/phi1_establish_communication/automaton
   python -m bench.run --suite horizon --runs 1 --egos 5 \
       --path-budget 200000 \
       --out results/paper/raw/complexity/horizon/boolean

The paper pipeline then merges those shard outputs with ``bench.merge`` and
runs ``bench.compare`` on the merged comparison families.


Reading The Outputs
-------------------

``bench.run`` writes ``runs.csv`` (one row per scenario, specification, ego,
and backend), ``summary.json`` (the same rows plus metadata), and ``steps.csv``
when ``--emit-steps`` is enabled. The columns to read first:

* ``locations``, ``mean_edges``, ``p95_edges``, ``edge_churn_rate``,
  ``mean_out_degree``, and ``p95_two_hop_neighborhood`` for the trace itself;
* ``mean_nanos``, ``p50_nanos``, ``p95_nanos``, ``p99_nanos``, and
  ``total_nanos`` for runtime;
* ``states_declared`` for reached automaton states and ``state_bound`` for the
  static ``2|L||phi|`` bound;
* ``peak_nodes`` and ``final_nodes`` for symbolic monitor size;
* ``paths``, ``reach_calls``, and ``escape_calls`` for spatial work;
* ``outcome`` and ``path_budget`` for refusals;
* ``robustness`` for lattice runs, ``verdict`` for Boolean ones;
* ``backend`` and ``batched`` when comparing to MoonLight.

The merged family directories are the canonical outputs for analysis. Use the
raw shard directories only to inspect one tool, one suite, one algebra, and one
specification in isolation.
