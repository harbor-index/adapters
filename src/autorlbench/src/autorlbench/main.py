import argparse
from pathlib import Path

from autorlbench.adapter import DEFAULT_HF_ENDPOINT, AutorlbenchAdapter


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Generate Harbor tasks for the issue level of AutoRLBench."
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
        help="Generate only these tasks, by task id (issue-03) or original name.",
    )
    parser.add_argument(
        "--upstream-dir",
        type=Path,
        default=None,
        help="A checkout of the original repository at the pinned commit. Cloned into the cache if omitted.",
    )
    parser.add_argument(
        "--hf-endpoint",
        default=DEFAULT_HF_ENDPOINT,
        help="Hugging Face endpoint the image builds download models and datasets from.",
    )
    parser.add_argument(
        "--pip-index-url",
        default="",
        help="Package index for the prepare scripts. Defaults to the image's pip configuration.",
    )
    args = parser.parse_args()

    adapter = AutorlbenchAdapter(
        output_dir=args.output_dir,
        limit=args.limit,
        overwrite=args.overwrite,
        task_ids=args.task_ids,
        upstream_dir=args.upstream_dir,
        hf_endpoint=args.hf_endpoint,
        pip_index_url=args.pip_index_url,
    )
    task_ids = adapter.run()
    print(f"Wrote {len(task_ids)} tasks to {args.output_dir}")


if __name__ == "__main__":
    main()
