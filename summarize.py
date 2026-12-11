#!/usr/bin/env python3
"""Print unit and model counts per state from inventory.csv."""
import csv
import sys
from collections import defaultdict
from pathlib import Path

STATES = ["Unbuilt", "Built", "Primed", "Painted"]


def main(path: Path) -> int:
    totals = defaultdict(lambda: [0, 0])  # (system, state) -> [units, models]
    systems = set()
    problems = []
    with path.open(newline="", encoding="utf-8") as f:
        for line, row in enumerate(csv.DictReader(f), start=2):
            state = (row.get("state") or "").strip().capitalize()
            system = (row.get("game_system") or "").strip() or "?"
            if state not in STATES:
                problems.append(f"line {line}: unknown state {row.get('state')!r}")
                continue
            try:
                models = int(row.get("model_count") or 0)
            except ValueError:
                problems.append(f"line {line}: model_count is not a number")
                models = 0
            systems.add(system)
            for key in ((system, state), ("All", state)):
                totals[key][0] += 1
                totals[key][1] += models

    for system in ["All"] + sorted(systems):
        units = sum(totals[(system, s)][0] for s in STATES)
        models = sum(totals[(system, s)][1] for s in STATES)
        print(f"\n{system}: {units} units, {models} models")
        for s in STATES:
            u, m = totals[(system, s)]
            print(f"  {s:<8} {u:>4} units  {m:>5} models")

    for p in problems:
        print(f"warning: {p}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    sys.exit(main(Path(sys.argv[1]) if len(sys.argv) > 1 else here / "inventory.csv"))
