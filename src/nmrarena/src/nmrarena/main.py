import argparse
from pathlib import Path

from rdkit import RDLogger

from nmrarena.adapter import NMRArenaAdapter


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate Harbor tasks for NMRArena.")
    parser.add_argument("--output-dir", type=Path, required=True, help="Directory to write task folders into.")
    parser.add_argument("--limit", type=int, default=None, help="Generate only the first N tasks.")
    parser.add_argument("--overwrite", action="store_true", help="Replace task folders that already exist.")
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Generate only these tasks, for example alkenes-q1 esters-q5.",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        default=None,
        help="A checkout of the original repository at the pinned commit. Cloned into the cache if omitted.",
    )
    args = parser.parse_args()

    RDLogger.DisableLog("rdApp.*")
    adapter = NMRArenaAdapter(
        output_dir=args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        upstream_dir=args.upstream_dir,
    )
    task_ids = adapter.run()
    print(f"Wrote {len(adapter.written)} tasks to {args.output_dir}")
    skipped = len(task_ids) - len(adapter.written)
    if skipped:
        print(f"Kept {skipped} existing task folders; pass --overwrite to replace them")
    for exclusion in adapter.exclusions:
        print(f"{exclusion.task_id} excluded: {exclusion.reason}")


if __name__ == "__main__":
    main()
