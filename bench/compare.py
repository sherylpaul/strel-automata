"""Cross-check backend verdicts recorded in ``runs.csv``.

This module compares automaton and MoonLight outputs that were produced by
``bench.run --backend both``.

    python -m bench.compare --out results/
"""

from __future__ import annotations

import argparse
import csv
import math
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from bench.baselines.moonlight import MARKER_SENTINEL
from bench.run import parse_runs

__all__ = ["Agreement", "compare_verdicts"]


@dataclass
class Agreement:
    """How two sources of verdicts compare."""

    scenario: str
    spec: str
    left: str
    right: str
    agree: int
    disagree: int
    disagreeing: list[int]

    @property
    def total(self) -> int:
        return self.agree + self.disagree


def compare_verdicts(
    rows: Sequence[Mapping[str, str]],
    *,
    tolerance: float = 1e-6,
    relative_tolerance: float = 1e-6,
) -> list[Agreement]:
    """Pair the backends' verdicts by ``(scenario, spec, ego)``.

    A run monitored in the lattice algebra reports a robustness, and the two
    backends are compared on that rather than on its sign, within tolerance.
    Comparing the sign alone would pass whenever both agree on satisfaction while
    disagreeing about by how much, which is the part the weighted construction is
    responsible for.

    :param tolerance: absolute agreement window on a robustness. Floating-point
        association differs between a fold over paths and MoonLight's own order,
        so exact equality is not the right test.
    :param relative_tolerance: agreement window proportional to the magnitude
        compared. An infinite label reaches MoonLight as the finite sentinel
        ``MARKER_SENTINEL``, and the formula shifts it by a small amount on the
        way through, so the two monitors report a saturated value as ``inf`` and
        as ``999999.5``. An absolute window alone scores that as a disagreement.
        The default puts the window near ``1.0`` at the sentinel and near
        ``1e-4`` at the magnitudes real robustness takes on these datasets, which
        is orders of magnitude below the smallest genuine difference observed.
    """

    def value(row: Mapping[str, str]) -> bool | float:
        raw = row.get("robustness", "")
        return float(raw) if raw not in ("", "None") else row["verdict"] == "True"

    def clamp(value: float) -> float:
        """An infinite label reaches MoonLight as a finite sentinel, so the two
        monitors report different numbers for the same saturated value."""
        if math.isinf(value):
            return math.copysign(MARKER_SENTINEL, value)
        return value

    def same(left: bool | float, right: bool | float) -> bool:
        if isinstance(left, bool) or isinstance(right, bool):
            return bool(left) == bool(right)
        return bool(
            np.isclose(
                clamp(left), clamp(right), rtol=relative_tolerance, atol=tolerance
            )
        )

    verdicts: dict[tuple[str, str, str], dict[str, bool | float]] = {}
    for row in rows:
        # A refused run abandoned its fold partway, so its verdict is a bound
        # rather than a value. Comparing it would count enumeration cost as
        # disagreement.
        if row.get("outcome", "ok") != "ok":
            continue
        key = (row["scenario"], row["spec"], row["ego"])
        verdicts.setdefault(key, {})[row["backend"]] = value(row)

    grouped: dict[tuple[str, str], list[tuple[int, bool, bool]]] = {}
    for (scenario, spec, ego), by_backend in verdicts.items():
        if {"automaton", "moonlight"} <= by_backend.keys():
            agrees = same(by_backend["automaton"], by_backend["moonlight"])
            grouped.setdefault((scenario, spec), []).append((int(ego), agrees, True))

    return [
        Agreement(
            scenario=scenario,
            spec=spec,
            left="automaton",
            right="moonlight",
            agree=sum(a == m for _, a, m in entries),
            disagree=sum(a != m for _, a, m in entries),
            disagreeing=sorted(ego for ego, a, m in entries if a != m),
        )
        for (scenario, spec), entries in sorted(grouped.items())
    ]


def _report(title: str, agreements: Sequence[Agreement]) -> None:
    print(f"\n{title}")
    print("-" * len(title))
    if not agreements:
        print("  (nothing to compare)")
        return
    for item in agreements:
        rate = 100.0 * item.agree / item.total if item.total else 0.0
        print(
            f"  {item.scenario:<10} {item.spec:<52} "
            f"{item.left} vs {item.right}: {item.agree}/{item.total} ({rate:.1f}%)"
        )
        if item.disagreeing:
            shown = item.disagreeing[:12]
            more = "" if len(shown) == len(item.disagreeing) else " ..."
            print(f"      disagreeing: {shown}{more}")
    _summarise(agreements)


def _summarise(agreements: Sequence[Agreement]) -> None:
    """One line per comparison, since this is the number the paper quotes."""
    agree = sum(item.agree for item in agreements)
    total = sum(item.total for item in agreements)
    split = sum(1 for item in agreements if item.disagree)
    rate = 100.0 * agree / total if total else 0.0
    print(
        f"  overall: {agree}/{total} ({rate:.4f}%) over {len(agreements)}"
        f" comparisons, {split} of which disagree anywhere"
    )


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(argv) if argv is not None else sys.argv[1:]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("results"))
    parser.add_argument("--trajectory-root", type=Path, default=Path("trajectory_data"))
    parser.add_argument("--run", type=int, default=1)
    parser.add_argument(
        "--runs",
        default=None,
        help="run selection like 1-100 or 1-5,20; overrides --run",
    )
    parser.add_argument(
        "--spatial",
        action="store_true",
        help="deprecated no-op; kept for compatibility with old invocations",
    )
    parser.add_argument(
        "--spatial-steps",
        type=int,
        default=12,
        help="deprecated no-op; kept for compatibility with old invocations",
    )
    parser.add_argument(
        "--specs",
        default=None,
        help="accepted for compatibility with bench.run stage selection",
    )
    parser.add_argument(
        "--algebra",
        choices=("boolean", "lattice"),
        default="boolean",
        help="accepted for compatibility with the compared runs",
    )
    args = parser.parse_args(raw_argv)

    try:
        args.runs = parse_runs(args.runs) if args.runs else [args.run]
    except ValueError as err:
        parser.error(str(err))

    if args.spatial or "--spatial-steps" in raw_argv:
        print(
            "note: the spatial oracle path was removed; "
            "bench.compare now performs backend agreement analysis only",
            file=sys.stderr,
        )

    runs = args.out / "runs.csv"
    if runs.is_file():
        with runs.open() as handle:
            rows = list(csv.DictReader(handle))
        _report("Verdicts: automaton vs moonlight", compare_verdicts(rows))
    else:
        print(f"note: {runs} not found; skipping verdict comparison", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
