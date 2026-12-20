"""Rebuild the one-based BBEH Mini strata from a local google-deepmind/bbeh checkout.

Run against upstream 80d12ca916b7158f22293fcf3144f4d3d854d4be.
Only row indices are emitted. Keep the original Mini order, including duplicates.
"""

import argparse
import json
from pathlib import Path


def pairs(path: Path) -> list[tuple[str, str]]:
    rows = json.loads(path.read_text(encoding="utf-8"))["examples"]
    # Linguini includes a shared prompt with different targets. Match both fields.
    return [(row["input"], row["target"]) for row in rows]


def rebuild(root: Path) -> dict[str, list[int]]:
    base = root / "bbeh"
    mini = pairs(base / "mini" / "data.json")
    if len(mini) != 460:
        raise ValueError(f"Expected 460 Mini rows, got {len(mini)}")

    tasks = sorted((base / "benchmark_tasks").glob("bbeh_*/task.json"))
    if len(tasks) != 23:
        raise ValueError(f"Expected 23 task files, got {len(tasks)}")

    groups: dict[str, list[int]] = {}
    owner: dict[int, str] = {}
    for path in tasks:
        slug = path.parent.name
        full = set(pairs(path))
        rows = [i for i, row in enumerate(mini, start=1) if row in full]
        for i in rows:
            if i in owner:
                raise ValueError(f"Mini row {i} matched both {owner[i]} and {slug}")
            owner[i] = slug
        groups[slug] = rows

    missing = sorted(set(range(1, len(mini) + 1)) - owner.keys())
    if missing:
        raise ValueError(f"Unmatched Mini rows: {missing}")
    for slug, rows in groups.items():
        if len(rows) != 20:
            raise ValueError(f"Expected 20 Mini rows for {slug}, got {len(rows)}")
    return groups


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="Root of the upstream BBEH checkout")
    groups = rebuild(parser.parse_args().root)
    lines = [f"  {json.dumps(slug)}: {json.dumps(rows)}" for slug, rows in groups.items()]
    print("{\n" + ",\n".join(lines) + "\n}")


if __name__ == "__main__":
    main()
