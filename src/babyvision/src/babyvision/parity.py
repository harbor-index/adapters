"""What the parity runs need on each side.

Both sides run all 388 questions. The 49 of --split parity are for a first check.

Harbor side: parity_agent.py sends the request built here, the one evaluate_model.py
sends. The prompt is cut out of the task's instruction, so the instruction is what is
being tested. One label can differ: upstream takes an image's MIME type from its file
extension, which is wrong for ten images. All ten are in the 49, because a model's endpoint
may refuse them. The scores come from the verifier's details.json files:

    uv run babyvision-parity metrics jobs/<job>

This prints the accuracy by upstream's rules, for the comparison with the original side, and
with the verifier's second question, as the published tasks are scored. Both come from the
same verdicts. It also prints the model IDs that the endpoint reported.

Original side: evaluate_model.py runs unchanged on its own meta_data.jsonl. For the first
check, write the 49 questions to data/babyvision_data/parity.jsonl of an upstream checkout
with its data unzipped:

    uv run babyvision-parity subset /path/to/BabyVision

Run one pass at a time, each with a new folder (--num-passes 1 --output-dir results/run1):
the files in a folder are always numbered from 1, so a second run replaces the first one's.
They don't say which model answered, so write down the ID that the endpoint reports. If a
question fails three times, evaluate_model.py stops and the whole pass is lost. An image that
the endpoint refuses therefore has to be left out on both sides.
"""

from __future__ import annotations

import argparse
import base64
import json
import re
from pathlib import Path, PurePosixPath

from .adapter import parity_ids, task_name
from .upstream import load_questions

# task-template/instruction.md, with upstream's prompt in the middle
INSTRUCTION = re.compile(
    r"Look at the image `(?P<image>/app/image\.(?:png|jpg|webp))` and answer the question below\.\n\n"
    r"(?P<prompt>.+)\n\n"
    r"Save your final answer to `/app/answer\.txt`, written as `\\boxed\{Answer\}`\.\s*",
    re.DOTALL,
)
MIME = {".png": "image/png", ".jpg": "image/jpeg", ".webp": "image/webp"}


def split_instruction(instruction: str) -> tuple[str, str]:
    """Return the image path and upstream's prompt."""
    match = INSTRUCTION.fullmatch(instruction)
    if not match:
        raise ValueError("this is not a BabyVision instruction")
    return match["image"], match["prompt"]


def chat_request(model: str, prompt: str, image_path: str, image: bytes) -> dict:
    """Return the arguments of evaluate_model.py's client.chat.completions.create call."""
    mime = MIME[PurePosixPath(image_path).suffix]
    url = f"data:{mime};base64,{base64.b64encode(image).decode('ascii')}"
    content = [{"type": "image_url", "image_url": {"url": url}}, {"type": "text", "text": prompt}]
    return {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "extra_body": {"reasoning": {"enabled": True}},
    }


def write_original_subset(checkout: Path) -> Path:
    """Copy the parity questions out of meta_data.jsonl, in upstream's order."""
    folder = checkout / "data" / "babyvision_data"
    chosen = parity_ids(load_questions(checkout))
    lines = (folder / "meta_data.jsonl").read_text(encoding="utf-8").split("\n")
    kept = [line for line in lines if line.strip() and int(json.loads(line)["taskId"]) in chosen]
    if len(kept) != len(chosen):
        raise ValueError(f"meta_data.jsonl has {len(kept)} of the {len(chosen)} parity questions")
    path = folder / "parity.jsonl"
    path.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")
    return path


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


def served_models(job: Path) -> list[str]:
    """Return the model IDs in the replies that parity_agent.py saved."""
    replies = (json.loads(path.read_text(encoding="utf-8")) for path in job.glob("*/agent/response.json"))
    return sorted({str(reply.get("model")) for reply in replies})


def report(details: list[dict]) -> dict:
    """Return the accuracy by both rules."""
    upstream = [d.get("upstream_score", 0) for d in details]  # 0 if there was no answer to judge
    result = {"questions": len(details), "upstream_rules": sum(upstream) / len(details)}
    if all(d["recheck_enabled"] for d in details):
        result["with_recheck"] = sum(d["reward"] for d in details) / len(details)
    # To read by hand: the second question should only refuse answers that are wrong or point to the reference
    result["changed_by_recheck"] = [
        {"task": task_name(d["task_id"]), "reference": d["reference"], "answer": d["answer"]}
        for d, score in zip(details, upstream, strict=True)
        if d["reward"] != score
    ]
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description="Prepare and evaluate the parity runs.")
    commands = parser.add_subparsers(dest="command", required=True)
    subset = commands.add_parser("subset", help="write the 49 questions of --split parity for evaluate_model.py")
    subset.add_argument("checkout", type=Path, help="BabyVision checkout with data/babyvision_data.zip unzipped")
    summary = commands.add_parser("metrics", help="print the accuracy of a Harbor job")
    summary.add_argument("job", type=Path, help="the job's folder")
    args = parser.parse_args()
    try:
        if args.command == "subset":
            print(f"Wrote {write_original_subset(args.checkout)}")
        else:
            result = report(read_details(args.job)) | {"served_models": served_models(args.job)}
            print(json.dumps(result, indent=2, ensure_ascii=False))
    except (OSError, ValueError) as error:
        parser.exit(1, f"babyvision-parity: {error}\n")


if __name__ == "__main__":
    main()
