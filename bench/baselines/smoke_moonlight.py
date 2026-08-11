"""Check that MoonLight and its JVM are usable.

    python -m bench.baselines.smoke_moonlight

Monitors one spatial formula over one run and prints what came back. If this
works, ``--backend moonlight`` will too.
"""

from __future__ import annotations

import sys

from bench.baselines.moonlight import measure_moonlight
from bench.scenarios import trajectory_scenario
from strel_automata import reachable_from_goal
from strel_automata.moonlight import to_moonlight


def main() -> int:
    expr = reachable_from_goal(3)
    print(to_moonlight(expr), end="")

    scenario = trajectory_scenario("trajectory_data", "2D", 1)
    records, result = measure_moonlight(scenario, "smoke", expr)

    print(f"locations monitored : {len(records)}")
    print(f"verdict shape       : {result.verdicts.shape}")
    print(f"satisfied at t=0    : {int(result.verdicts[:, 0].sum())}")
    print(f"valid until t       : {result.valid_until}")
    print(f"monitor time        : {result.monitor_nanos / 1e9:.3f} s")
    print(f"batched             : {result.batched}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
