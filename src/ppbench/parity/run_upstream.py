"""Run the pinned direct-ask benchmark on a checked parity dataset.

From src/ppbench: uv run --frozen python parity/run_upstream.py DATASET NEW_OUTPUT
Use --limit 5 for the first five manifest entries.
"""

import argparse
import asyncio
import json
import os
import subprocess
import sys
import tempfile
from collections import Counter
from pathlib import Path

from ppbench_adapter.check_task_set import check_task_set
from ppbench_adapter.parity import MODEL

HERE = Path(__file__).resolve().parent
MANIFEST = HERE.parent / "parity_task_ids.json"
UPSTREAM = "https://github.com/approximatelabs/pencil-puzzle-bench.git"
REVISION = "518012b082873f4d1691e320d2de00a0b896dafa"


def checkout(directory: Path, source: str) -> None:
    env = os.environ.copy()
    env.pop("DEEPSEEK_API_KEY", None)
    for command in (
        ["clone", "--quiet", "--no-checkout", source, str(directory)],
        ["-C", str(directory), "checkout", "--quiet", "--detach", REVISION],
        ["-C", str(directory), "apply", str(HERE / "upstream.patch")],
    ):
        subprocess.run(["git", *command], env=env, check=True)


def select_tasks(dataset: Path) -> dict[str, Path]:
    from ppbench import load_dataset

    from ppbench_adapter.adapter import task_name

    names = json.loads(MANIFEST.read_text())
    check_task_set(dataset, names)
    golden = {task_name(record): record for record in load_dataset("golden")}
    tasks = {}
    for name in names:
        task = dataset / name.split("/")[-1]
        config = json.loads((task / "tests" / "config.json").read_text())
        record = golden[name]
        if config != {k: record[k] for k in ("pid", "puzzlink_url")}:
            raise ValueError(f"URL or type mismatch for {name}")
        tasks[config["puzzlink_url"]] = task
    if len(tasks) != 40:
        raise ValueError(f"Expected 40 unique parity URLs, found {len(tasks)}")
    return tasks


async def run(args):
    from ppbench.benchmarks import DirectAskStrategy
    from ppbench.benchmarks import run as benchmark
    from upstream_scoring import TASKS

    TASKS.update(select_tasks(args.dataset))
    urls = list(TASKS)[: args.limit]
    args.output.mkdir(parents=True, exist_ok=False)
    results = await benchmark(
        models=[MODEL],
        strategies=[DirectAskStrategy],
        puzzles=urls,
        output_dir=str(args.output),
        concurrency=args.concurrency,
    )
    by_url = {r.summary.puzzle_url: r for r in results}
    rows = []
    for url in urls:
        name = "approximatelabs/" + TASKS[url].name
        result = by_url.get(url)
        if result is None:
            rows.append(
                {"task": name, "error": "Missing upstream result", "solved": None}
            )
            continue
        details = result.detail_data.get("verifier", {})
        error = result.summary.error_type
        if not error and "is_success" not in details:
            error = "Verifier error"
        rows.append(
            {
                "task": name,
                "solved": details.get("is_success"),
                "rejected_by": details.get("rejected_by"),
                "error": error,
                **result.detail_data["metrics"],
            }
        )
    (args.output / "results.json").write_text(json.dumps(rows, indent=2) + "\n")
    print("rejected_by", dict(Counter(row.get("rejected_by") for row in rows)))
    if any(row["error"] for row in rows):
        raise SystemExit("Upstream failures recorded in results.json")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--limit", type=int, choices=range(1, 41), default=40)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument(
        "--source", default=UPSTREAM, help="Upstream URL or local Git clone"
    )
    args = parser.parse_args()
    # Import PPBench only after the temporary checkout is on the import path.
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(tmp) / "pencil-puzzle-bench"
        checkout(repo, args.source)
        sys.path.insert(0, str(repo))
        sys.dont_write_bytecode = True
        import ppbench

        if Path(ppbench.__file__).resolve().parent != repo / "ppbench":
            raise RuntimeError("PPBench was loaded outside the pinned checkout")
        asyncio.run(run(args))


if __name__ == "__main__":
    main()
