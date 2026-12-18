"""Check generated tasks against the upstream FrontierFinance records.

Parity runs the adapter's instruction and environment on both sides, so it
cannot catch an error in them. This check covers the parts that come from
upstream: each task's instruction must hold its upstream query verbatim with
its query date, and tests/rubrics.jsonl must equal its upstream record.

Usage (from src/frontier-finance):

  uv run python check_upstream.py ../../datasets/frontier-finance [--data-path PATH]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from frontier_finance.adapter import load_queries


def check_task(task: Path, upstream: dict[str, dict]) -> list[str]:
    record = json.loads((task / "tests" / "rubrics.jsonl").read_text(encoding="utf-8"))
    query = upstream.get(str(record.get("query_id")))
    if query is None:
        return [f"{task.name}: query_id {record.get('query_id')!r} is not upstream"]
    problems = []
    if record != query:
        problems.append(f"{task.name}: tests/rubrics.jsonl differs from upstream")
    # Bytes, not read_text: two upstream queries contain \r\n, which text mode rewrites.
    instruction = (task / "instruction.md").read_bytes().decode("utf-8")
    if f"<query>\n{query['query']}\n</query>" not in instruction:
        problems.append(f"{task.name}: instruction.md lacks the upstream query")
    if f"asked on **{query['query_date']}**" not in instruction:
        problems.append(f"{task.name}: instruction.md lacks the query date")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("tasks_dir", type=Path)
    parser.add_argument(
        "--data-path",
        type=Path,
        default=None,
        help="Local frontier_finance_public.jsonl (default: download from Hugging Face)",
    )
    args = parser.parse_args()

    upstream = {str(q["query_id"]): q for q in load_queries(args.data_path)}
    tasks = sorted(p for p in args.tasks_dir.iterdir() if (p / "task.toml").is_file())
    problems = [p for task in tasks for p in check_task(task, upstream)]
    for problem in problems:
        print(problem)
    print(
        f"{len(tasks)} tasks checked against {len(upstream)} upstream queries: "
        f"{len(problems)} problems"
    )
    if problems or not tasks:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
