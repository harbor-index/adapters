"""Execute the original pinned notebook's case function via the agreed transport."""
import argparse
import json
from pathlib import Path

from human_behavior_bench.adapter import PACKAGE, task_id
from human_behavior_bench.transport import StructuredChat
from notebooks import load_pinned


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--notebooks", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--task-ids", nargs="+", help="Override the default frozen parity IDs")
    args = parser.parse_args()
    selected = set(args.task_ids or [])
    parity = set(json.loads((PACKAGE / "parity_ids.json").read_text()))
    notebooks = list(load_pinned(args.notebooks))
    known = {task_id(case) for _, _, cases, _, _ in notebooks for case in cases}
    if selected - known:
        parser.error(f"Unknown task IDs: {selected - known}")
    args.output.mkdir(parents=True, exist_ok=False)
    aggregates = {}
    for category, _, cases, ns, original in notebooks:
        scores = []
        for case in cases:
            name = task_id(case)
            if not (name in selected if selected else case["case_id"] in parity):
                continue
            llm = StructuredChat(args.model, args.output / f"{name}.requests.jsonl")
            row = original(llm, json.dumps(case))
            (args.output / f"{name}.json").write_text(json.dumps(row) + "\n")
            scores.append(row)
        if scores:
            aggregates[category] = ns["aggregate_cases"](scores)
    (args.output / "categories.json").write_text(json.dumps(aggregates, indent=2) + "\n")


if __name__ == "__main__":
    main()
