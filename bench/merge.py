"""Merge shard outputs from ``bench.run`` into one family artifact.

Usage::

    python -m bench.merge --out results/merged --inputs results/shard-a results/shard-b
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

__all__ = ["main"]


def _read_rows(path: Path) -> list[dict[str, str]]:
    with path.open(newline="") as handle:
        return list(csv.DictReader(handle))


def _write_rows(path: Path, rows: list[dict[str, str]]) -> None:
    if not rows:
        return
    with path.open("w", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def _sort_key(row: dict[str, str]) -> tuple[Any, ...]:
    return (
        row.get("backend", ""),
        row.get("scenario", ""),
        row.get("spec", ""),
        int(row.get("ego", "0")),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--inputs", type=Path, nargs="+", required=True)
    parser.add_argument("--label", default=None, help="human label for merged metadata")
    args = parser.parse_args(argv)

    run_rows: list[dict[str, str]] = []
    step_rows: list[dict[str, str]] = []
    shards: list[dict[str, Any]] = []

    for folder in args.inputs:
        runs_csv = folder / "runs.csv"
        summary_json = folder / "summary.json"
        if not runs_csv.is_file() or not summary_json.is_file():
            print(f"error: shard missing runs.csv or summary.json: {folder}", file=sys.stderr)
            return 1
        runs = _read_rows(runs_csv)
        run_rows.extend(runs)
        steps_csv = folder / "steps.csv"
        if steps_csv.is_file():
            step_rows.extend(_read_rows(steps_csv))
        with summary_json.open() as handle:
            summary = json.load(handle)
        shards.append(
            {
                "path": str(folder),
                "runs": len(runs),
                "steps": len(_read_rows(steps_csv)) if steps_csv.is_file() else 0,
                "meta": summary.get("meta", {}),
            }
        )

    if not run_rows:
        print("error: no runs to merge", file=sys.stderr)
        return 1

    args.out.mkdir(parents=True, exist_ok=True)
    run_rows.sort(key=_sort_key)
    _write_rows(args.out / "runs.csv", run_rows)
    if step_rows:
        step_rows.sort(
            key=lambda row: (
                row.get("scenario", ""),
                row.get("spec", ""),
                int(row.get("ego", "0")),
                int(row.get("step", "0")),
            )
        )
        _write_rows(args.out / "steps.csv", step_rows)

    summary = {
        "meta": {
            "merged": True,
            "label": args.label,
            "shards": shards,
            "run_count": len(run_rows),
            "step_count": len(step_rows),
        },
        "runs": run_rows,
    }
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2))
    print(
        f"wrote {args.out / 'runs.csv'} ({len(run_rows)} runs from {len(args.inputs)} shards)"
    )
    if step_rows:
        print(f"wrote {args.out / 'steps.csv'} ({len(step_rows)} rows)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
