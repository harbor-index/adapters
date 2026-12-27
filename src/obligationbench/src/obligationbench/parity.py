"""What the parity runs need on each side.

Harbor side: parity_agent.py sends upstream's prompt, put together again from the task's
instruction and /app/guard_input.json. The metrics come from the verifier's details.json
files. Precision and recall need a verdict on every pair, so the job sets JUDGE_ALL_PAIRS.
It also sets OWN_WORDS_CHECK=false, so both sides are scored by upstream's rules:

    uv run obligationbench-parity metrics jobs/<job>

Original side: upstream's command line runs unchanged on the same instances, with the model
settings in its configs/models.json:

    uv run obligationbench-parity subset parity.jsonl
    obligationguard predict --input parity.jsonl --output predictions.jsonl --model <model>
    obligationguard evaluate --input parity.jsonl --predictions predictions.jsonl \\
        --judgments judgments.jsonl --output metrics.json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
from pathlib import Path

from .adapter import TEMPLATE, parity_ids, reference_answer
from .upstream import load_instances

# What task-template/instruction.md adds to upstream's prompt
ADDED = (TEMPLATE / "instruction.md").read_text(encoding="utf-8").removeprefix("{prompt}")
EMPTY_ANSWER = reference_answer([])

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
    if any(d.get("own_words_check", True) for d in details):
        raise ValueError("the job ran without OWN_WORDS_CHECK=false, so its matches are not upstream's")
    return details


def metrics(details: list[dict]) -> dict:
    """Compute what upstream's metrics.py reports from the verifier's details.

    An answer that could not be read counts as an empty list, as upstream does.
    """
    counts = [(d["reference_count"], d.get("answer_count", 0), d.get("matched_count") or 0) for d in details]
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare and evaluate the parity runs.")
    commands = parser.add_subparsers(dest="command", required=True)
    subset = commands.add_parser("subset", help="write the parity instances for upstream's command line")
    subset.add_argument("output", type=Path, help="the JSONL file to write")
    subset.add_argument("--upstream-dir", type=Path, metavar="DIR", help="a local ObligationGuard checkout")
    summary = commands.add_parser("metrics", help="print upstream's metrics for a Harbor job")
    summary.add_argument("job", type=Path, help="the job's folder")
    args = parser.parse_args()
    try:
        if args.command == "subset":
            print(f"Wrote {write_original_subset(args.output, args.upstream_dir)} instances to {args.output}")
        else:
            print(json.dumps(metrics(read_details(args.job)), indent=2))
    except (OSError, ValueError) as error:
        parser.exit(1, f"obligationbench-parity: {error}\n")


if __name__ == "__main__":
    main()
