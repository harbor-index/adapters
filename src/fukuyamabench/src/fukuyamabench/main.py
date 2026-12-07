import argparse
from pathlib import Path

from rdkit import RDLogger

from fukuyamabench.adapter import FukuyamaBenchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for FukuyamaBench."
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        required=True,
        help="Directory to write task folders into.",
    )
    parser.add_argument(
        "--limit", type=int, default=None, help="Generate only the first N tasks."
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="Replace task folders that already exist.",
    )
    parser.add_argument(
        "--task-ids",
        nargs="+",
        default=None,
        help="Generate only these tasks, for example a001 c013.",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        default=None,
        help="A checkout of the original repository at the pinned commit. Cloned into the cache if omitted.",
    )
    parser.add_argument(
        "--include-unscorable",
        action="store_true",
        help="Also generate the cases whose reference pathway cannot pass the original evaluator.",
    )
    args = parser.parse_args()

    # The reference data holds SMILES that RDKit warns about or rejects; the summary below reports what matters.
    RDLogger.DisableLog("rdApp.*")
    adapter = FukuyamaBenchAdapter(
        output_dir=args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        upstream_dir=args.upstream_dir,
        include_unscorable=args.include_unscorable,
    )
    task_ids = adapter.run()
    print(f"Wrote {len(task_ids)} tasks to {args.output_dir}")
    for exclusion in adapter.exclusions:
        status = "included (unscorable)" if args.include_unscorable else "excluded"
        print(f"{exclusion.case_id} {status}: {exclusion.reason}")


if __name__ == "__main__":
    main()
