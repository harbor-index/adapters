"""Build an upstream-format data directory holding only the Harbor parity subset.

The upstream harness has no task filter, so the original side is run on a copy
of HardSecBench_Data whose result_filtered.json lists only the parity seeds.
Seed directories are copied unchanged. Selection uses the adapter's own
parity_task_ids(), so both sides run exactly the same 92 tasks.

Usage (from src/hardsecbench):
  uv run python parity/make_subset.py --source-dir <HardSecBench checkout> --out <dir> [--task-ids ...]

<dir> must not exist or must be empty, unless --overwrite is given.
"""

import argparse
import json
import shutil
from pathlib import Path

from hardsecbench.adapter import EXCLUDED_TASKS, parity_task_ids
from hardsecbench.upstream import load_seeds, prepare_data


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source-dir", type=Path, default=None)
    ap.add_argument(
        "--cache-dir", type=Path, default=Path.home() / ".cache" / "harbor-hardsecbench"
    )
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument(
        "--overwrite", action="store_true", help="Delete --out first if it is not empty"
    )
    ap.add_argument(
        "--task-ids", nargs="+", default=None, help="Restrict further (sanity check)"
    )
    args = ap.parse_args()

    data_dir = prepare_data(args.source_dir, args.cache_dir)
    seeds = [s for s in load_seeds(data_dir) if s.task_id not in EXCLUDED_TASKS]
    keep = parity_task_ids(seeds)
    if args.task_ids:
        unknown = set(args.task_ids) - keep
        if unknown:
            raise SystemExit(f"Not in the parity subset: {sorted(unknown)}")
        keep = set(args.task_ids)
    uuids = {s.uuid for s in seeds if s.task_id in keep}

    meta = json.loads((data_dir / "result_filtered.json").read_text(encoding="utf-8"))
    for cwe in meta["cwes"].values():
        cwe["seeds"] = [s for s in cwe.get("seeds", []) if s.get("seed_uuid") in uuids]
    meta["cwes"] = {k: v for k, v in meta["cwes"].items() if v["seeds"]}

    if args.out.exists() and (not args.out.is_dir() or any(args.out.iterdir())):
        if not args.overwrite:
            raise SystemExit(
                f"{args.out} exists and is not empty; pass --overwrite to replace it"
            )
        if not args.out.is_dir() or args.out.is_symlink():
            raise SystemExit(f"{args.out} is not a directory; remove it yourself")
        shutil.rmtree(args.out)
    args.out.mkdir(parents=True, exist_ok=True)
    for seed in seeds:
        if seed.uuid in uuids:
            shutil.copytree(
                seed.seed_dir, args.out / seed.seed_dir.parent.name / seed.uuid
            )
    (args.out / "result_filtered.json").write_text(
        json.dumps(meta, indent=2), encoding="utf-8"
    )
    (args.out / "parity_task_ids.txt").write_text(
        "\n".join(sorted(s.task_id for s in seeds if s.uuid in uuids)) + "\n"
    )
    print(f"{len(uuids)} seeds written to {args.out}")


if __name__ == "__main__":
    main()
