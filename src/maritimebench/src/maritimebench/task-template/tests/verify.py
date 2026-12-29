"""Verifier for one MaritimeBench question.

Reads the agent's answer from ``/app/answer.txt`` and grades it as upstream
OpenCompass grades a reply (open-compass/opencompass at
88cc770542f9074c91aa8bc6b8cac91a3fcbd124, Apache-2.0, dataset config
``opencompass/configs/datasets/maritimebench/maritimebench_gen.py``):

- ``parse_bracketed_answer`` with ``options='A|B|C|D'``
  (``opencompass/utils/text_postprocessors.py``), reproduced below without
  changes: the first ``<A>``, ``<B>``, ``<C>`` or ``<D>`` in the text, or the
  empty string if there is none;
- ``AccEvaluator``: the parsed letter is correct if it equals the reference
  letter as a string.

Reward: 1 if correct, else 0. A missing, empty, unreadable or oversized
(> MAX_ANSWER_BYTES) answer file scores 0.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

OPTIONS = "A|B|C|D"
MAX_ANSWER_BYTES = 256 * 1024


# --- Upstream parser (verbatim) ----------------------------------------------


def parse_bracketed_answer(text: str, options: str) -> str:
    match = re.search(rf"<({options})>", text)
    if match:
        return match.group(1)
    return ""


# --- Harbor side --------------------------------------------------------------


def read_answer(path: Path) -> tuple[str | None, str]:
    """Return (content, status). Content is None when there is nothing to grade."""
    try:
        if not path.is_file():
            return None, "missing-file"
        if path.stat().st_size > MAX_ANSWER_BYTES:
            return None, "oversized-file"
        return path.read_bytes().decode("utf-8", errors="replace"), "ok"
    except OSError as exc:
        return None, f"unreadable-file: {exc.__class__.__name__}"


def evaluate(task: dict, answer_path: Path) -> dict:
    content, status = read_answer(answer_path)
    predicted = "" if content is None else parse_bracketed_answer(content, OPTIONS)
    correct = str(predicted) == str(task["answer"])
    return {
        "index": task["index"],
        "answer_file_status": status,
        "predicted": predicted,
        "expected": task["answer"],
        "correct": correct,
        "reward": 1 if correct else 0,
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--task-data", type=Path, required=True)
    parser.add_argument("--answer", type=Path, required=True)
    parser.add_argument("--reward-file", type=Path, required=True)
    parser.add_argument("--details-file", type=Path, required=True)
    args = parser.parse_args()

    task = json.loads(args.task_data.read_text(encoding="utf-8"))
    result = evaluate(task, args.answer)

    args.reward_file.parent.mkdir(parents=True, exist_ok=True)
    args.details_file.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    args.reward_file.write_text(f"{result['reward']}\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
