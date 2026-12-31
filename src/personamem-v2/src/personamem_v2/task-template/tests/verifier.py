"""Grade one PersonaMem-v2 query.

The agent's response is read from /workspace/answer.txt and the ground truth
from /tests/ground_truth.json. Scoring re-implements upstream's MCQ evaluation
(PersonaMem-v2 inference.py, extract_final_answer + check_mcq_correctness):

1. The response is searched with upstream's answer patterns, in upstream's
   order, case-insensitively; the first pattern that matches gives the letter.
   No extra formats are accepted (a bare "B" is not an answer upstream either).
2. The answer is correct iff that letter's option text equals the correct
   answer text.

Reward is 1.0 (correct) or 0.0. A missing or empty answer file scores 0.0.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

GROUND_TRUTH_PATH = Path("/tests/ground_truth.json")
ANSWER_PATH = Path("/workspace/answer.txt")
LOG_DIR = Path("/logs/verifier")

# Upstream's patterns in upstream's order. Upstream also lists "Final Answer:"
# and "Answer:" separately from their lowercase forms; with IGNORECASE those
# are the same pattern, so each appears once here.
ANSWER_PATTERNS = [
    re.compile(p, re.IGNORECASE | re.MULTILINE)
    for p in (
        r"\$\\boxed\{([A-Z])\}\$",
        r"\\boxed\{([A-Z])\}",
        r"final answer:\s*([A-Z])",
        r"answer:\s*([A-Z])",
        r"final answer is\s*\$?\\boxed\{([A-Z])\}\$?",
        r"final answer is\s*([A-Z])",
        r"the answer is\s*\$?\\boxed\{([A-Z])\}\$?",
        r"the answer is\s*([A-Z])",
        r"\b([A-Z])\.\s*$",
    )
]


def extract_letter(response: str) -> str:
    """Return the upper-case answer letter, or "" if no pattern matches."""
    if not response:
        return ""
    for pattern in ANSWER_PATTERNS:
        match = pattern.search(response)
        if match:
            return match.group(1).upper()
    return ""


def load_response(path: Path | None = None) -> tuple[str, str]:
    """Return (status, text); status is "ok", "empty" or "missing"."""
    path = ANSWER_PATH if path is None else path
    if not path.is_file():
        return "missing", ""
    text = path.read_bytes().decode("utf-8", errors="replace")
    return ("ok" if text.strip() else "empty"), text


def grade(ground_truth: dict, response: str) -> dict:
    letter = extract_letter(response)
    chosen = ground_truth["options"].get(letter, "") if letter else ""
    correct = bool(letter) and chosen == ground_truth["correct_answer"]
    return {
        "reward": 1.0 if correct else 0.0,
        "extracted_letter": letter,
        "correct_letter": ground_truth["correct_letter"],
        "correct": correct,
    }


def main() -> None:
    ground_truth = json.loads(GROUND_TRUTH_PATH.read_text(encoding="utf-8"))
    status, response = load_response()
    result = grade(ground_truth, response)

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    (LOG_DIR / "reward.json").write_text(json.dumps({"reward": result["reward"]}) + "\n")
    (LOG_DIR / "reward.txt").write_text(f"{result['reward']}\n")
    details = {
        "answer_status": status,
        "response_chars": len(response),
        **result,
        "persona_id": ground_truth.get("persona_id"),
        "query_index": ground_truth.get("query_index"),
        "pref_type": ground_truth.get("pref_type"),
    }
    (LOG_DIR / "grading_details.json").write_text(json.dumps(details, indent=2) + "\n")
    print(
        f"answer={status} extracted={result['extracted_letter'] or '-'} "
        f"correct_letter={result['correct_letter']} reward={result['reward']}"
    )


if __name__ == "__main__":
    main()
