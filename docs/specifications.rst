Benchmark Specification Semantics
=================================

This note documents the semantics differences that matter for the benchmark
specifications shipped in this repository. It is not a general STREL language
specification.


Semantics Compared Here
-----------------------

The benchmark results mix three semantics contexts:

* the original paper semantics;
* the automaton semantics implemented in ``src/``, where spatial witnesses are
  simple paths only;
* MoonLight semantics as implemented by the external baseline tool.

`bench.compare` therefore reports backend agreement, not oracle correctness.
When two backends disagree, the specification family determines how surprising
that disagreement is.


Specification-Family Risk Notes
-------------------------------

``reachable_from_goal``, ``mutual_reach``, ``establish_communication``
   Highest risk against the original paper semantics. These specifications use
   ``somewhere[1,...]``, and the paper's derived behavior there is
   cycle-sensitive.

``reach_avoid``
   Low risk against MoonLight for Boolean comparisons. It uses
   ``reach[0,...]``, so it avoids the known positive-lower-bound ``reach``
   mismatch.

``escape_cluster``
   Low semantic risk in Boolean comparison. Separately, MoonLight may still
   have operational problems with unbounded temporal structure.

``surround``
   Low-to-moderate risk. It avoids the strongest ``somewhere[1,...]`` issue,
   but it still depends on backend behavior for ``reach[0,d]`` and
   ``escape[d,]``.


Interpretation Note For The Original Paper
------------------------------------------

For the positive-lower-bound ``somewhere`` specifications, MoonLight and the
automaton may agree with each other more often than either agrees with the
original paper semantics, because both avoid that cycle-based derived behavior
in practice.
