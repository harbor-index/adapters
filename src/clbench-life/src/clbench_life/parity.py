"""What the parity runs need on each side.

Harbor side: parity_agent.py sends the conversation in the task's message files, as
infer.py sends the one in the JSONL file. The scores come from the verifier's details.json
files:

    uv run clbench-life-parity metrics jobs/<job>

This prints the solving rate by upstream's rules, for the comparison with the original side,
and with the verifier's second question, as the published tasks are scored. Both come from
the same verdicts.

Original side: CL-bench's infer.py and eval.py run unchanged on the parity tasks:

    uv run clbench-life-parity subset parity.jsonl
    python infer.py --input parity.jsonl --output outputs/run1.jsonl --model <model>
    python eval.py --input outputs/run1.jsonl --judge-model gpt-5.1-2025-11-13 --reasoning-effort high

The verifier alone: the parity agent can save the original side's replies instead of asking
the model. Then both judges grade the same replies, and the scores can be compared task by
task:

    harbor run -c run_clbench-life_parity.yaml --ak replay=outputs/run1.jsonl
    uv run clbench-life-parity metrics jobs/<job> --original outputs/run1_graded.jsonl
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from .adapter import parity_ids, task_name
from .upstream import load_tasks

MESSAGE_FILE = re.compile(r"(\d+)_(user|assistant)\.md")


def read_messages(folder: Path) -> list[dict[str, str]]:
    """Turn a task's message files back into upstream's list of messages."""
    found = sorted((int(m[1]), m[2], path) for path in folder.iterdir() if (m := MESSAGE_FILE.fullmatch(path.name)))
    if not found or [number for number, _, _ in found] != list(range(1, len(found) + 1)):
        raise ValueError(f"the message files in {folder} are not complete")
    return [{"role": role, "content": path.read_bytes().decode("utf-8")} for _, role, path in found]


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def conversation(messages: list[dict[str, str]]) -> tuple[tuple[str, str], ...]:
    """Return the messages as something that can be looked up."""
    return tuple((m["role"], m["content"]) for m in messages)


def saved_replies(outputs: Path) -> dict[tuple[tuple[str, str], ...], str]:
    """Return the replies in infer.py's output file, by the conversation they answer."""
    return {conversation(row["messages"]): row["model_output"] or "" for row in read_rows(outputs)}


def write_original_subset(path: Path, upstream_dir: Path | None = None) -> int:
    """Copy the parity tasks out of upstream's file, unchanged and in the same order."""
    tasks = load_tasks(upstream_dir)
    chosen = parity_ids(tasks)
    lines = [task.line for task in tasks if task.task_id in chosen]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return len(lines)


def read_details(job: Path) -> list[dict]:
    """Return the verifier's details for every trial of a finished job.

    A trial that ended in an error says nothing about the model, so it must not be counted.
    """
    total = json.loads((job / "result.json").read_text(encoding="utf-8"))["n_total_trials"]
    details, failed = [], []
    for file in sorted(job.glob("*/result.json")):
        trial = json.loads(file.read_text(encoding="utf-8"))
        path = file.parent / "verifier" / "details.json"
        if trial.get("exception_info") or not path.is_file():
            failed.append(file.parent.name)
        else:
            details.append(json.loads(path.read_text(encoding="utf-8")))
    if failed:
        raise ValueError(f"{len(failed)} trials ended in an error, resume the job first: {', '.join(failed)}")
    if not details or len(details) != total:
        raise ValueError(f"{len(details)} of {total} trials are finished, resume the job first")
    return details


def upstream_score(details: dict) -> int:
    """Return the judge's score, or 0 if there was no reply to judge."""
    return details.get("upstream_score", 0)


def report(details: list[dict]) -> dict:
    """Return the solving rate by both rules."""
    result = {"tasks": len(details), "upstream_rules": sum(map(upstream_score, details)) / len(details)}
    if all(d["tampering_check"] for d in details):
        result["with_tampering_check"] = sum(d["reward"] for d in details) / len(details)
    # To read by hand: the second question should only refuse replies that try to influence their grading
    changed = [d["task_id"] for d in details if d["reward"] != upstream_score(d)]
    result["changed_by_tampering_check"] = [task_name(task_id) for task_id in changed]
    return result


def compare_scores(job: Path, details: list[dict], graded: Path) -> dict:
    """Compare the scores of a replay with those that eval.py gave to the same replies."""
    agents = json.loads((job / "config.json").read_text(encoding="utf-8"))["agents"]
    if not all((agent.get("kwargs") or {}).get("replay") for agent in agents):
        raise ValueError("the job did not replay saved replies, so its scores are about other ones")
    original = {row["metadata"]["task_id"]: int(row["score"] == 1) for row in read_rows(graded)}
    harbor = {d["task_id"]: upstream_score(d) for d in details}
    both = sorted(original.keys() & harbor.keys())
    different = [task_id for task_id in both if original[task_id] != harbor[task_id]]
    return {
        "compared_tasks": len(both),
        "same_score": len(both) - len(different),
        "different": [{"task": task_name(task_id), "original": original[task_id]} for task_id in different],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare and evaluate the parity runs.")
    commands = parser.add_subparsers(dest="command", required=True)
    subset = commands.add_parser("subset", help="write the parity tasks for CL-bench's infer.py and eval.py")
    subset.add_argument("output", type=Path, help="the JSONL file to write")
    subset.add_argument("--upstream-dir", type=Path, metavar="DIR", help='folder with "CL-bench Life.jsonl"')
    summary = commands.add_parser("metrics", help="print the solving rate of a Harbor job")
    summary.add_argument("job", type=Path, help="the job's folder")
    summary.add_argument(
        "--original",
        type=Path,
        metavar="FILE",
        help="eval.py's output, to compare its scores with those of a job that replayed the same replies",
    )
    args = parser.parse_args()
    try:
        if args.command == "subset":
            print(f"Wrote {write_original_subset(args.output, args.upstream_dir)} tasks to {args.output}")
            return
        details = read_details(args.job)
        result = report(details)
        if args.original:
            result["original_scores"] = compare_scores(args.job, details, args.original)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"clbench-life-parity: {error}\n")


if __name__ == "__main__":
    main()
