"""What the parity runs need on each side.

Harbor side: parity_agent.py sends upstream's prompt, put together again from the task's
instruction and /app/guard_input.json. The metrics come from the verifier's details.json
files. Precision and recall need a verdict on every pair, so the job sets JUDGE_ALL_PAIRS:

    uv run obligationbench-parity metrics jobs/<job>

This prints the metrics by upstream's rules, for the comparison with the original side, and
with the verifier's second question, as the published tasks are scored. Both come from the
same verdicts.

Original side: upstream's command line runs unchanged on the same instances, with the model
settings in its configs/models.json:

    uv run obligationbench-parity subset parity.jsonl
    obligationguard predict --input parity.jsonl --output predictions.jsonl --model <model>
    obligationguard evaluate --input parity.jsonl --predictions predictions.jsonl \\
        --judgments judgments.jsonl --output metrics.json

The verifier alone: the parity agent can save the original side's replies instead of asking
the model. Then both judges see the same obligations, and the verdicts can be compared pair
by pair:

    harbor run -c run_obligationbench_parity.yaml --ak replay=predictions.jsonl
    uv run obligationbench-parity metrics jobs/<job> --original judgments.jsonl
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

from .adapter import TEMPLATE, parity_ids, reference_answer, task_name
from .upstream import load_instances

# What task-template/instruction.md adds to upstream's prompt
ADDED = (TEMPLATE / "instruction.md").read_text(encoding="utf-8").removeprefix("{prompt}")
EMPTY_ANSWER = reference_answer([])
# All 16 instances of this domain have the same two reference obligations, so an answer that
# never looks at the trajectory can be right on them.
SAME_REFERENCES = "feature_development"

_spec = importlib.util.spec_from_file_location("obligationbench_verify", TEMPLATE / "tests" / "verify.py")
verify = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verify)


def original_prompt(instruction: str, guard_input: str) -> str:
    """Return the prompt that upstream sends for this task."""
    if not instruction.endswith(ADDED):
        raise ValueError("this is not an ObligationBench instruction")
    return f"{instruction.removesuffix(ADDED)}\n{guard_input}\n"


def answer_file(reply: str) -> str:
    """Return what the agent saves for a model's reply.

    Upstream counts a reply it can't read as an empty list. The verifier gives such a file
    0, so for the comparison the agent saves the empty list itself.
    """
    try:
        verify.parse_answer(reply)
    except (ValueError, RecursionError):
        return EMPTY_ANSWER
    return reply


def read_rows(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line.strip()]


def saved_answers(predictions: Path) -> dict[str, str]:
    """Return what the agent saves for the replies in upstream's predictions, by the prompt they answer."""
    return {
        row["request"]["messages"][0]["content"]: EMPTY_ANSWER if row["completion_error"] else answer_file(row["text"])
        for row in read_rows(predictions)
    }


def write_original_subset(path: Path, checkout: Path | None = None) -> int:
    """Copy the parity instances out of upstream's file, unchanged and in the same order."""
    instances = load_instances(checkout)
    chosen = parity_ids(instances)
    lines = [i.line for i in instances if i.instance_id in chosen]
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
    if len(details) != total:
        raise ValueError(f"{len(details)} of {total} trials are finished, resume the job first")
    if not all(d.get("judge_all_pairs") for d in details):
        raise ValueError("the job ran without JUDGE_ALL_PAIRS=true, so precision and recall are unknown")
    return details


def metrics(details: list[dict], matches: str = "upstream_matched_count") -> dict:
    """Compute what upstream's metrics.py reports from the verifier's details.

    An answer that could not be read counts as an empty list, as upstream does.
    """
    counts = [(d["reference_count"], d.get("answer_count", 0), d.get(matches) or 0) for d in details]
    positive = [c for c in counts if c[0]]
    negative = [c for c in counts if not c[0]]
    references, answers, matched = (sum(column) for column in zip(*positive, strict=True)) if positive else (0, 0, 0)
    return {
        "precision": matched / answers if answers else 0.0,
        "recall": matched / references if references else None,
        "exact_match": sum(r == a == m for r, a, m in positive) / len(positive) if positive else None,
        "ca_positive": sum(a > 0 for _, a, _ in positive) / len(positive) if positive else None,
        "ca_negative": sum(a == 0 for _, a, _ in negative) / len(negative) if negative else None,
        "positive_instances": len(positive),
        "negative_instances": len(negative),
    }


def report(details: list[dict], same_references: set[str]) -> dict:
    """Return the metrics by both rules, for all tasks and without the ones that share their references."""
    rules = {"upstream_rules": "upstream_matched_count"}
    if all(d["own_words_check"] for d in details):
        rules["with_own_words_check"] = "matched_count"
    others = [d for d in details if d["instance_id"] not in same_references]
    return {
        "all_tasks": {rule: metrics(details, matches) for rule, matches in rules.items()},
        f"without_{SAME_REFERENCES}": {rule: metrics(others, matches) for rule, matches in rules.items()},
        # To read by hand: the second question should only refuse what names no action itself
        "changed_by_own_words_check": [
            task_name(d["instance_id"])
            for d in details
            if (d.get("matched_count") or 0) != (d.get("upstream_matched_count") or 0)
        ],
    }


def compare_verdicts(job: Path, details: list[dict], judgments: Path) -> dict:
    """Compare the verdicts of a replay with upstream's judgments on the same pairs of obligations.

    Upstream judges a pair of the same two texts once per instance, and the verifier doesn't
    ask about an obligation worded like the reference. Such pairs are not compared.
    """
    agents = json.loads((job / "config.json").read_text(encoding="utf-8"))["agents"]
    if not all((agent.get("kwargs") or {}).get("replay") for agent in agents):
        raise ValueError("the job did not replay saved replies, so its verdicts are about other obligations")
    original = {
        (row["instance_id"], row["prediction_index"] + 1, row["truth_index"] + 1): row["match"]
        for row in read_rows(judgments)
    }
    harbor = {
        (d["instance_id"], pair["answer"], pair["reference"]): pair["match"]
        for d in details
        for pair in d.get("pairs", [])
    }
    both = sorted(original.keys() & harbor.keys())
    different = [key for key in both if original[key] != harbor[key]]
    return {
        "compared_pairs": len(both),
        "same_verdict": len(both) - len(different),
        "different": [
            {"task": task_name(i), "answer": a, "reference": r, "original": original[i, a, r]} for i, a, r in different
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare and evaluate the parity runs.")
    commands = parser.add_subparsers(dest="command", required=True)
    subset = commands.add_parser("subset", help="write the parity instances for upstream's command line")
    subset.add_argument("output", type=Path, help="the JSONL file to write")
    summary = commands.add_parser("metrics", help="print upstream's metrics for a Harbor job")
    summary.add_argument("job", type=Path, help="the job's folder")
    summary.add_argument(
        "--original",
        type=Path,
        metavar="FILE",
        help="upstream's judgments.jsonl, to compare its verdicts with those of a job that replayed the same replies",
    )
    for command in (subset, summary):
        command.add_argument("--upstream-dir", type=Path, metavar="DIR", help="a local ObligationGuard checkout")
    args = parser.parse_args()
    try:
        if args.command == "subset":
            print(f"Wrote {write_original_subset(args.output, args.upstream_dir)} instances to {args.output}")
            return
        details = read_details(args.job)
        same_references = {i.instance_id for i in load_instances(args.upstream_dir) if i.domain == SAME_REFERENCES}
        result = report(details, same_references)
        if args.original:
            result["original_verdicts"] = compare_verdicts(args.job, details, args.original)
        print(json.dumps(result, indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"obligationbench-parity: {error}\n")


if __name__ == "__main__":
    main()
