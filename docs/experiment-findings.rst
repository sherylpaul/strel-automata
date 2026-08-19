Experiment Findings
===================

This page summarizes the current data under ``results/paper/``. Unless noted
otherwise, every number below is a median over the merged ``runs.csv`` for the
named family, taken over the rows with ``outcome == "ok"``.

The findings are organized around five kinds of measurement that the current
pipeline records cleanly:

* scenario descriptors recorded on every run row: ``mean_edges``,
  ``p95_edges``, ``edge_churn_rate``, ``mean_out_degree``, and
  ``p95_two_hop_neighborhood``;
* automaton size via ``states_declared`` rather than an invented pre-pruning
  machine size;
* latency via ``p50/p95/p99`` and trace totals;
* symbolic monitor size via ``peak_nodes`` and ``final_nodes``;
* spatial work via ``paths`` and refusals.

``peak_rss_bytes`` is intentionally not a headline metric here. It is a
process-wide high-water mark, not a clean monitor memory measurement.

The recorded run used:

* synthetic comparison runs: ``2D`` and ``3D``, runs ``1-100``, ``5`` egos per
  scenario, ``501`` steps, path budget ``200000``;
* SwarmLab comparison runs: maps ``1-5``, all drone egos;
* complexity runs: the named families under ``results/paper/complexity``;
* Python ``3.12.13``, numpy ``2.5.2``, commit ``ba26100``, on a 56-core Linux
  host with ``JOBS=28`` and BLAS pinned to one thread.

Two caveats on coverage.

The scenario descriptor columns were added in ``ba26100`` and the synthetic and
complexity families were re-measured with them. The SwarmLab shards were not:
they carry the earlier 31-column schema, so SwarmLab rows have timings but no
descriptor columns. SwarmLab graph structure is quoted from
``trajectory_data/STATISTICS.rst`` below and is labelled as such.

Separately, every lattice comparison against MoonLight on this page was
recorded before two defects in the quantitative path were fixed, and understates
agreement as a result. Timing, path counts, automaton size, and all Boolean
results are unaffected. The details are under `Baseline Agreement`_.


What The Experiments Cover
--------------------------

The paper runner has two explicit grids.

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

The ``density`` family regenerates the 2D dataset at sensing radii 5 through
30. Its shards used to name every scenario ``2D_run1`` regardless of radius, so
merging them pooled six distinct traces under one name and the radius survived
only in the shard path. ``bench.run --scenario-tag`` now infixes it, giving
``2D_r20_run1``, and the density stage of ``run_paper_experiments.sh`` passes
it. The density numbers below predate that change and are read from the raw
shards under ``results/paper/raw/complexity/density/{algebra}/r{radius}``;
after the next density run they can be read from the merged family directly.


Scenario Descriptors
--------------------

The scenario columns are the first thing to read before interpreting monitor
cost. They are computed once per trace and are identical across backends, so
they describe the workload rather than the tool.

Medians over the 100 synthetic scenarios, with the across-scenario range where
it is wide:

=====  =====  ==========  =========  ==========  ==========  =========
Suite  ``L``  mean_edges  p95_edges  churn/step  out-degree  p95 2-hop
=====  =====  ==========  =========  ==========  ==========  =========
2D     100    140.9       179.5      150.8       1.41        6
3D     30     56.5        82.0       31.9        1.88        8
=====  =====  ==========  =========  ==========  ==========  =========

``mean_edges`` ranges over ``136.6-147.0`` on ``2D`` and ``50.6-62.2`` on
``3D``; the other columns are similarly tight. ``edge_churn_rate`` is the mean
number of edge insertions plus deletions per timestep, so ``2D`` replaces on
the order of its whole edge set every step and ``3D`` replaces about half of
it. Both suites are sparse and violently unstable.

SwarmLab has no descriptor columns in the current rows. From
``trajectory_data/STATISTICS.rst``, its maps range from ``|L| = 6`` to ``21``
and from mean out-degree ``0.28`` to ``6.95``, and their topology changes tens
of times over a whole flight rather than at every step.

``mean_out_degree`` counts successors: the mean over locations of how many
neighbours a spatial operator can step to. On a directed graph that is the
out-degree and equals ``number_of_edges / |L|``, so the synthetic figures are
unchanged from the earlier definition; on the undirected SwarmLab graphs an
edge is a successor of both its endpoints, and dividing edges by locations
would report half the branching factor. Note that it is still an average over
locations, about half of which have no neighbour at all on ``2D``;
``p95_two_hop_neighborhood`` is the better predictor of spatial cost, as the
density family below shows.


Baseline Agreement
------------------

There is no internal oracle. MoonLight is the only reference, and
``bench.compare`` pairs the two backends by ``(scenario, spec, ego)``. Boolean
runs are compared on the verdict. Lattice runs are compared on robustness with
absolute tolerance ``1e-6``. Refused automaton runs are excluded because they
report a bound rather than a value.

Boolean agreement on the synthetic suites is 5822/6000 ego comparisons
(97.03%), with 118 of the 1200 ``(scenario, spec)`` pairs disagreeing
somewhere:

================================  ==============  =====================
Specification                     Ego agreement   Pairs with a mismatch
================================  ==============  =====================
``escape_cluster``                1000/1000       0/200
``phi2_reach_avoid``              1000/1000       0/200
``surround``                      1000/1000       0/200
``phi1_establish_communication``  999/1000        1/200
``reachable_from_goal``           975/1000        24/200
``mutual_reach``                  848/1000        93/200
================================  ==============  =====================

``phi1_establish_communication`` is exact on ``2D`` and 499/500 on ``3D``. On
SwarmLab, Boolean agreement is 78/86: ``phi2_reach_avoid`` agrees exactly
(43/43), and every mismatch is ``phi1_establish_communication`` on maps 3 and 5.

The mismatches sit where ``specifications.rst`` predicts them: the
``somewhere[1,...]`` family, whose derived behavior is cycle-sensitive. The
families that avoid a positive lower bound on ``reach`` agree exactly.

.. warning::

   Every lattice figure in this section is superseded. The recorded MoonLight
   lattice runs were produced while ``to_moonlight`` rendered each atomic
   predicate as ``x > 0.5`` under the ``minmax`` domain. MoonLight scores
   ``x > c`` as ``x - c``, so every quantitative verdict it returned was shifted
   by ``0.5``, and most of the disagreement reported below is that shift. The
   SwarmLab lattice runs have a second defect: ``swarmlab_scenario`` took no
   ``quantitative`` flag, so those runs monitored Boolean labels lifted to the
   lattice bounds and no margin ever decided a value. Both are fixed; the
   numbers below are what the superseded data says, kept until the lattice
   shards are rerun. Boolean figures are unaffected by either defect.

Lattice agreement is 2031/5285 (38.43%) on the synthetic suites:

================================  ====================
Specification                     Robustness agreement
================================  ====================
``escape_cluster``                1000/1000
``phi1_establish_communication``  999/1000
``mutual_reach``                  32/1000
``phi2_reach_avoid``              0/1000
``reachable_from_goal``           0/1000
``surround``                      0/285
================================  ====================

Reading that number requires knowing how saturated values are compared. An
infinite label reaches MoonLight as the finite sentinel
``MARKER_SENTINEL = 1e6``, and the formula shifts it slightly on the way
through: where the automaton returns ``inf`` for
``phi1_establish_communication``, MoonLight returns ``999999.5``. Comparing
those with an absolute window alone scores 999 rows that agree perfectly well
as disagreements. ``bench.compare`` therefore clamps an infinite value onto the
sentinel and compares with ``np.isclose`` at both an absolute and a relative
tolerance of ``1e-6``, which allows about ``1.0`` of drift at the sentinel and
about ``1e-4`` at the magnitudes real robustness takes here. The relative
window is three orders of magnitude below the smallest genuine difference
observed, so it absorbs the encoding drift without absorbing any disagreement.

That tolerance is worth about a thousand rows on the recorded data, carrying
``phi1_establish_communication`` from 0/1000 to 999/1000. It stays in place
after the threshold fix, since markers still reach MoonLight as ``1e6`` where
the automaton reports ``inf``, but it should have far less to absorb.

The residual disagreement below is therefore an upper bound, and a loose one.
Rerunning two 30-step probes with the threshold corrected gives exact agreement
where a constant ``0.5`` used to sit: 3 of 4 comparisons on ``2D``
``phi2_reach_avoid`` and ``reachable_from_goal``, and 12 of 15 on SwarmLab map 3
``phi2_reach_avoid`` once its labels are quantitative. What survives is
non-constant -- ``0.403`` on one synthetic row, ``15`` to ``74`` on three
SwarmLab rows -- which is the path-aggregation difference the comparison was
built to find.

On the superseded data the sign was the only thing the two monitors shared:

* ``escape_cluster``: 1000/1000 sign agreement (and exact);
* ``phi1_establish_communication``: 999/1000;
* ``phi2_reach_avoid``: 992/1000;
* ``reachable_from_goal``: 972/1000;
* ``mutual_reach``: 898/1000;
* ``surround``: 285/285 on the comparable rows;
* SwarmLab: ``phi1_establish_communication`` 35/43 on sign;
  ``phi2_reach_avoid`` 43/43 on sign.

Almost all of that disagreement is the rendering defect rather than a
path-aggregation difference. On the superseded data the absolute difference is
exactly ``0.5`` on 981/1000 ``phi2_reach_avoid`` comparisons, 429/1000
``mutual_reach``, 270/1000 ``reachable_from_goal``, and 282/285 comparable
``surround`` rows. It is signed both ways -- 249 rows at ``-0.5`` and 245 at
``+0.5`` on ``2D`` ``phi2_reach_avoid`` -- because a negation flips the sign of
the shift, which is what identified it as a rendering constant rather than a
bias in either monitor. The differences that are not exactly ``0.5`` are spread
continuously, and those are the ones worth reading after the rerun.

The constant was never a MoonLight quantity: ``0.5`` does not occur anywhere in
the engine sources under ``.cache/moonlight-master``. It was the Boolean
round-trip threshold in ``strel_automata.moonlight.to_moonlight``, applied in a
domain where the signal is already a robustness. The threshold now defaults to
``0.0`` under ``minmax``, which leaves the margin intact and still reproduces
the Boolean reading ``margin > 0``.

``surround`` is compared on only 285 of 1000 egos under the lattice algebra;
the other 715 exceeded the path budget and are excluded.


Latency Against MoonLight
-------------------------

Median seconds per step, Boolean algebra:

================================  ===========  ===========  ========
Suite / specification             Automaton    MoonLight    Ratio
================================  ===========  ===========  ========
``2D / surround``                 1.62e-06     4.38e-04     270x
``2D / reachable_from_goal``      2.59e-06     3.73e-03     1438x
``2D / phi2_reach_avoid``         1.72e-06     4.43e-04     258x
``2D / escape_cluster``           4.09e-06     1.28e-04     31x
``2D / mutual_reach``             2.04e-05     3.26e-02     1596x
``2D / phi1_establish_...``       7.53e-03     6.96e-03     0.92x
``3D / surround``                 1.16e-06     8.34e-05     72x
``3D / reachable_from_goal``      1.56e-06     1.56e-04     100x
``3D / phi2_reach_avoid``         1.98e-06     7.19e-05     36x
``3D / escape_cluster``           1.65e-06     4.89e-05     30x
``3D / mutual_reach``             2.68e-06     1.40e-03     523x
``3D / phi1_establish_...``       6.75e-03     2.76e-04     0.04x
================================  ===========  ===========  ========

SwarmLab medians:

=================================  ===========  ===========  ========
Suite / specification              Automaton    MoonLight    Ratio
=================================  ===========  ===========  ========
``swarmlab / phi2_reach_avoid``    7.53e-07     2.64e-05     35x
``swarmlab / phi1_establish_...``  2.05e-03     5.39e-05     0.03x
=================================  ===========  ===========  ========

The split is sharp and consistent:

* on the five cheaper synthetic specifications, the automaton is tens to more
  than a thousand times faster than MoonLight;
* on ``phi1_establish_communication``, the automaton is slightly slower on
  ``2D`` and much slower on ``3D``;
* on SwarmLab, the automaton wins on ``phi2_reach_avoid`` and loses heavily on
  ``phi1_establish_communication``.

Two caveats apply to the MoonLight column. First, MoonLight evaluates the whole
trace offline; its per-step figure is that total divided by the step count, so
it is amortized throughput, not online latency, and it cannot produce a verdict
prefix at all. Second, MoonLight evaluates all egos in a single call whenever
the formula is not ego-dependent, and the harness divides that call across the
egos. Only ``mutual_reach`` is genuinely per-ego.


Path Work, Tail Latency, And Refusals
-------------------------------------

The algebra decides whether spatial search short-circuits. Median automaton
cost on ``2D``, with ``p99`` alongside the mean per-step time:

================================  =========  =========  ======  =========  =========  ======  =======
Specification                     Bool s/st  Bool p99   Paths   Latt s/st  Latt p99   Paths   Refused
================================  =========  =========  ======  =========  =========  ======  =======
``escape_cluster``                4.09e-06   1.29e-06   4       4.36e-06   1.32e-06   4       0/500
``surround``                      1.62e-06   6.85e-07   1       1.34e-03   7.80e-03   41455   416/500
``phi2_reach_avoid``              1.72e-06   9.62e-07   9       1.96e-05   3.03e-05   14      0/500
``reachable_from_goal``           2.59e-06   7.70e-07   14      1.10e-05   3.32e-04   145     0/500
``mutual_reach``                  2.04e-05   2.46e-04   328     5.91e-05   1.25e-03   1039    0/500
``phi1_establish_communication``  7.53e-03   1.36e-02   801     7.54e-03   1.30e-02   801     0/500
================================  =========  =========  ======  =========  =========  ======  =======

Under the Boolean algebra ``surround`` settles on a single witness path. Under
the lattice algebra it does not short-circuit at all. On ``2D``, 416/500 egos
refuse and the comparable rows already have median cost ``1.34e-03`` s/step and
``41455`` paths. On ``3D``, 299/500 egos refuse and the comparable rows reach
``9.74e-03`` s/step and ``409672`` paths, with a ``p99`` of ``1.67e-01``.

The ``p99`` column earns its place twice. On the cheap specifications it sits
*below* the mean: 99% of steps are cheaper than the average, so the mean is set
by a handful of steps above the 99th percentile rather than by typical work.
On the expensive ones it sits an order of magnitude above the mean, which is
the number that matters against a sampling period.

``phi1_establish_communication`` costs the same in both algebras: its cost is
temporal unrolling, not spatial enumeration. ``escape_cluster`` is likewise
unchanged, because its result saturates.


Automaton Size And Symbolic State
---------------------------------

The lazily declared state count is fixed per specification and independent of
the location count, while the static bound scales with it. ``peak_nodes``, the
largest diagram the monitor carried, tracks the declared state count rather
than the trace:

================================  ======  ==========  ===========  ===========
Specification                     States  Bound (2D)  Peak (bool)  Peak (latt)
================================  ======  ==========  ===========  ===========
``escape_cluster``                1       1000        2            3
``surround``                      1       2600        1            3
``phi2_reach_avoid``              3       1800        2            3
``reachable_from_goal``           12      4600        12           13
``mutual_reach``                  12      5800        12           13
``phi1_establish_communication``  102     41800       103          104
================================  ======  ==========  ===========  ===========

The pattern is the claim: on the temporal specification ``peak_nodes`` is
``states_declared + 1``, and on the spatial ones it stays in the single digits
no matter how many paths the transition enumerates. Symbolic memory tracks the
specification; enumeration cost does not.

The ``horizon`` family isolates the temporal effect. Varying the bounded
horizon of ``establish_comms`` on ``2D_run1``:

========  ======  ==========  =====  =========  =========
Horizon   States  Peak nodes  Paths  s/step     p99 s
========  ======  ==========  =====  =========  =========
1         3       4           46     6.93e-06   1.16e-04
5         7       8           178    4.00e-05   2.69e-04
10        12      13          814    3.17e-04   4.86e-04
25        27      28          814    9.32e-04   1.55e-03
50        52      53          814    2.72e-03   5.04e-03
100       102     103         814    9.39e-03   1.70e-02
========  ======  ==========  =====  =========  =========

Beyond horizon 10 the path count is flat for a fixed ego and run, but cost and
symbolic size keep growing with the unrolled temporal state. The static bound
grows with it too, from 2200 at horizon 1 to 41000 at horizon 100.

The ``hop-location`` family holds the specification shape fixed and varies hop
bound together with location count on the restricted ``2D`` traces. The
descriptor columns make the restriction concrete: ``2D_L10`` has mean_edges
``1.39`` and p95 two-hop ``1``, ``2D_L25`` has ``8.90`` and ``2``, ``2D_L50``
has ``35.47`` and ``3``, and ``2D_L100`` has ``140.87`` and ``6``. So the
prefix restriction thins the graph super-linearly, not just the node count.

``states_declared`` stays at 12 across the whole grid. Under the Boolean
algebra, median step time stays between ``1.41e-06`` and ``3.29e-06`` across
``L in {10,25,50,100}`` and ``hops in {2,...,6}``. Under the lattice algebra,
only the largest restriction responds to the hop bound: at ``2D_L100`` median
paths rise from 61 to 807 and cost from ``7.53e-06`` to ``4.27e-05`` s/step as
the hop bound goes 2 to 6, while ``2D_L10`` stays flat at 6 paths throughout.
The hop bound only costs anything once there is something within reach of it.


Scenario Complexity And Density
-------------------------------

The density family regenerates the 2D dataset at sensing radii 5 through 30,
holding ``|L| = 100``. The descriptor columns give the sweep a measured axis
rather than a nominal one:

=======  ==========  =========  ==========  ==========  =========
Radius   mean_edges  p95_edges  out-degree  churn/step  p95 2-hop
=======  ==========  =========  ==========  ==========  =========
5        28.6        48         0.29        44.4        2
10       59.4        85         0.59        82.1        3
15       97.9        131        0.98        116.9       5
20       142.7       180        1.43        150.9       7
25       191.8       240        1.92        185.4       9
30       244.6       300        2.45        221.1       12
=======  ==========  =========  ==========  ==========  =========

Radius 20 reproduces the shipped ``2D`` dataset, as its ``142.7`` mean edges
against the suite's ``140.9`` confirms.

Under the Boolean algebra every specification stays cheap across the whole
range. ``surround`` holds at exactly 1 path and ``8.20e-07`` to ``1.72e-06``
s/step; ``phi2_reach_avoid`` goes ``9.73e-07`` to ``2.76e-06`` on 1 to 30
paths; ``mutual_reach`` peaks at ``1.51e-05``. Doubling the graph density
changes Boolean cost by a small factor.

Under the lattice algebra the same sweep is where monitoring breaks. Medians
over 25 rows per cell, with refusals:

======  ================  ===============  ================  ========
Radius  mutual_reach      reachable        surround          surround
        s/step, paths     s/step, paths    s/step, paths     refused
======  ================  ===============  ================  ========
5       3.98e-06, 2       2.99e-06, 2      1.67e-04, 913     0/25
10      5.55e-06, 28      3.51e-06, 10     2.63e-04, 1590    0/25
15      1.38e-05, 195     5.43e-06, 49     4.34e-04, 4849    0/25
20      7.90e-05, 1634    1.13e-05, 176    2.58e-03, 82854   21/25
25      3.27e-04, 7059    2.88e-05, 542    --                25/25
30      1.25e-03, 26798   6.03e-05, 1214   --                25/25
======  ================  ===============  ================  ========

``mutual_reach`` grows its path count by four orders of magnitude and its cost
by three across a radius change of six; ``surround`` refuses outright from
radius 20 on, and by radius 25 no ego finishes at all.

The refusal boundary tracks ``p95_two_hop_neighborhood``, which is 5 at the
last radius that completes and 7 at the first that refuses. It does not track
``states_declared``, which is 1 for ``surround`` at every radius. This family
is the clearest demonstration in the repository that quantitative monitoring
fails from spatial path growth, not from automaton size.

One case runs the other way. ``phi1_establish_communication`` gets *faster* as
the graph densifies, from ``1.16e-02`` to ``7.56e-03`` s/step, while its path
count rises from 260 to 930. Its cost is dominated by carrying unresolved
temporal obligations, and a denser graph discharges them sooner.


SwarmLab
--------

The five maps have 6 to 21 locations and 601 to 801 steps. Their topology
changes tens of times over a whole flight rather than at every step. Median
automaton step times by map, Boolean algebra:

=====  =========  =====  =========  =========
Map    Locations  Steps  phi2       phi1
=====  =========  =====  =========  =========
1      15         601    7.81e-07   1.88e-03
2      17         601    7.54e-07   2.47e-03
3      21         801    7.19e-07   8.11e-03
4      6          601    7.53e-07   1.75e-03
5      10         751    7.15e-07   1.40e-03
=====  =========  =====  =========  =========

``phi1_establish_communication`` costs three to four orders of magnitude more
than ``phi2_reach_avoid`` on the same traces, again from temporal structure.
Its ``p99`` is around ``1.4e-02`` on every map, so the bounded horizon sets the
tail regardless of map size. Map 3 is the outlier on the mean because it is the
only dense map (mean out-degree 6.95 against 0.28 to 0.92 elsewhere), and it is
the only SwarmLab case with a nonzero median path count for
``phi1_establish_communication``: ``1433`` against ``0`` on the others.

Boolean and lattice medians are nearly identical on these traces, but that says
less than it appears to: the recorded lattice runs monitored Boolean labels,
because ``swarmlab_scenario`` took no ``quantitative`` flag. Every value
saturated to a lattice bound and no margin ever decided a fold, which is the
cheapest thing the lattice algebra can do. Whether quantitative semantics are
actually free at this scale is an open question until these shards are rerun.

These rows also predate the scenario descriptor columns. Rerunning the SwarmLab
shards will fill in ``mean_edges``, ``edge_churn_rate``, and
``p95_two_hop_neighborhood`` for them, which would let the map-3 outlier be
stated in the same terms as the density family rather than by reference to the
dataset statistics.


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
when ``--emit-steps`` is enabled. The columns to read first, and the claim each
one answers:

* ``locations``, ``mean_edges``, ``p95_edges``, ``edge_churn_rate``,
  ``mean_out_degree``, and ``p95_two_hop_neighborhood`` -- scenario hardness is
  visible in the trace itself, before any monitor runs;
* ``p50_nanos``, ``p95_nanos``, and ``p99_nanos`` -- whether monitoring is fast
  enough to be online, against the sampling period. ``mean_nanos`` alone hides
  both tails, in either direction;
* ``mean_nanos``, ``total_nanos``, and ``steps`` -- per-trace and per-step cost
  reconcile by construction, since ``total_nanos`` is the sum of the same
  pass's step times;
* ``states_declared`` against ``state_bound`` -- the size bound holds.
  ``state_bound`` is the static ``2|L||phi|`` syntactic bound, not a
  pre-pruning machine size;
* ``peak_nodes``, ``final_nodes``, and ``peak_pending`` -- symbolic memory
  tracks the specification rather than the trace;
* ``paths``, ``reach_calls``, and ``escape_calls`` -- transition cost escapes
  the state bound;
* ``outcome`` and ``path_budget`` -- where it stops working. ``verdict`` is
  meaningless unless ``outcome == "ok"``;
* ``robustness`` for lattice runs, ``verdict`` for Boolean ones;
* ``backend`` and ``batched`` when comparing to MoonLight. Per-ego MoonLight
  times are not independent measurements when ``batched`` is true.

The ``per-step`` family additionally emits ``steps.csv``, one row per timestep
with ``nanos``, ``nodes``, ``pending``, and ``paths``. It is the right input
for showing that symbolic size is flat over a trace whose path count is not.

The merged family directories are the canonical outputs for analysis. Use the
raw shard directories only to inspect one tool, one suite, one algebra, and one
specification in isolation -- or, for the density family, to recover the
sensing radius.
