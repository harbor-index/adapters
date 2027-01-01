"""What the parity runs need on each side.

Harbor side: parity_agent.py sends the conversation in the task's message files, as
infer.py sends the one in the JSONL file. The scores come from the verifier's details.json
files:

    uv run clbench-life-parity metrics jobs/<job>

This prints the solving rate by upstream's rules, for the comparison with the original side,
and with the verifier's second question, as the published tasks are scored. Both come from
the same verdicts. It also prints the model IDs that the endpoint reported.

Original side: CL-bench's infer.py and eval.py run unchanged on the parity tasks:

    uv run clbench-life-parity subset parity.jsonl
    python infer.py --input parity.jsonl --output outputs/run1.jsonl --model <model>
    python eval.py --input outputs/run1.jsonl --judge-model gpt-5.1-2025-11-13 --reasoning-effort high
    uv run clbench-life-parity metrics jobs/<job> --original outputs/run1_graded.jsonl

With --original, both rates are printed for the tasks that have a score on the original side,
and the others are named. infer.py leaves out a conversation that the model's API refuses; on
the Harbor side its trial ends in an error, however often it is run.

The verifier alone: the parity agent can save the original side's replies instead of asking
the model. Then both judges grade the same replies, and metrics also compares the scores task
by task. The judge doesn't always give the same verdict, so grade the replies a second time
with eval.py. Where its own two scores differ, a difference from the verifier means nothing:

    python eval.py --input outputs/run1.jsonl --output outputs/run1_again.jsonl --judge-model ... (as above)
    harbor run -c run_clbench-life_parity.yaml --ak replay=outputs/run1.jsonl
    uv run clbench-life-parity metrics jobs/<job> --original outputs/run1_graded.jsonl outputs/run1_again.jsonl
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


def original_scores(graded: Path) -> dict[str, int]:
    """Return the scores in eval.py's output by task name."""
    return {task_name(row["metadata"]["task_id"]): int(row["score"] == 1) for row in read_rows(graded)}


def read_details(job: Path, original: dict[str, int] | None = None) -> tuple[list[dict], list[str]]:
    """Return the verifier's details for every trial of a finished job, and the tasks left out.

    A trial that ended in an error says nothing about the model, so it must not be counted.
    Tasks without a score on the original side are left out if its scores are given.
    """
    total = json.loads((job / "result.json").read_text(encoding="utf-8"))["n_total_trials"]
    details, failed, left_out = [], [], []
    for file in sorted(job.glob("*/result.json")):
        trial = json.loads(file.read_text(encoding="utf-8"))
        name = trial["task_name"].rpartition("/")[2]
        path = file.parent / "verifier" / "details.json"
        if original is not None and name not in original:
            left_out.append(name)
        elif trial.get("exception_info") or not path.is_file():
            failed.append(file.parent.name)
        else:
            details.append(json.loads(path.read_text(encoding="utf-8")))
    if failed:
        raise ValueError(f"{len(failed)} trials ended in an error, resume the job first: {', '.join(failed)}")
    finished = len(details) + len(left_out)
    if finished != total:
        raise ValueError(f"{finished} of {total} trials are finished, resume the job first")
    if not details:
        raise ValueError("there is no score to report")
    return details, left_out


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


def served_models(job: Path) -> list[str]:
    """Return the model IDs in the replies that parity_agent.py saved."""
    replies = (json.loads(path.read_text(encoding="utf-8")) for path in job.glob("*/agent/response.json"))
    return sorted({str(reply.get("model")) for reply in replies})


def is_replay(job: Path) -> bool:
    agents = json.loads((job / "config.json").read_text(encoding="utf-8"))["agents"]
    return all((agent.get("kwargs") or {}).get("replay") for agent in agents)


def compare(job: Path, details: list[dict], originals: list[dict[str, int]]) -> dict:
    """Return the original side's solving rate and, for a replay, the scores that are not the same."""
    harbor = {task_name(d["task_id"]): upstream_score(d) for d in details}
    first = originals[0]
    if unknown := sorted(first.keys() - harbor.keys()):
        raise ValueError(f"the job has no trial for {len(unknown)} tasks of the original side: {', '.join(unknown)}")
    result: dict = {"original_side": sum(first.values()) / len(first)}
    if is_replay(job):
        rows = [
            {"task": task, "harbor": harbor[task], "original": [scores.get(task) for scores in originals]}
            for task in sorted(first)
        ]
        different = [row for row in rows if {row["harbor"], *row["original"]} != {row["harbor"]}]
        result["same_replies"] = {"same_score": len(rows) - len(different), "different": different}
    return result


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
        nargs="+",
        default=[],
        metavar="FILE",
        help="eval.py's output for the original side, and for a replay a second one for the same replies",
    )
    args = parser.parse_args()
    try:
        if args.command == "subset":
            print(f"Wrote {write_original_subset(args.output, args.upstream_dir)} tasks to {args.output}")
            return
        originals = [original_scores(path) for path in args.original]
        details, left_out = read_details(args.job, originals[0] if originals else None)
        result = report(details) | {"served_models": served_models(args.job)}
        if originals:
            result |= compare(args.job, details, originals) | {"left_out": left_out}
        print(json.dumps(result, indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"clbench-life-parity: {error}\n")


if __name__ == "__main__":
    main()
