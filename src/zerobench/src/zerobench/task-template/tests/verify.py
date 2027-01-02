"""Grade one ZeroBench answer.

Reads /app/answer.txt as if it were the model's reply and grades it with the code
from ZeroBench's README: what is inside the last pair of curly braces has to equal
the reference answer, ignoring case. The reward is 1 if it does, otherwise 0.

A missing answer file, a link or directory in its place, and a file over
MAX_ANSWER_BYTES score 0.
"""

import json
import re
import stat
from pathlib import Path

TASK_DATA = Path("/tests/task_data.json")
ANSWER_FILE = Path("/app/answer.txt")
LOGS_DIR = Path("/logs/verifier")
MAX_ANSWER_BYTES = 256 * 1024


# fmt: off
def grade(model_response, ground_truth):
    """Return the parsed answer and whether it is correct.

    Copied from "Code" in the README of https://github.com/jonathan-roberts1/zerobench
    at commit 0debbe43deddfe54f9965a6fdfd4f70a20d8ab62 (MIT, see LICENSE-ZeroBench).
    """
    formatted_response = model_response.strip().lower()

    # Try to extract final answer from curly braces
    try:
        pattern = r"\{(.*?)\}"
        parsed_answer = re.findall(pattern, formatted_response)[-1]
    except IndexError:
        parsed_answer = ''

    # Evaluate answer
    correct = (
        parsed_answer[:len(ground_truth)].lower() == ground_truth.strip().lower()
        and len(parsed_answer) == len(ground_truth.strip())
    )
    return parsed_answer, correct
# fmt: on


def read_answer(path):
    """Return the text of the answer file, or "" if there is nothing to grade."""
    try:
        info = path.lstat()
    except OSError:
        return ""
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_ANSWER_BYTES:
        return ""
    return path.read_bytes().decode("utf-8-sig", errors="replace")


def main():
    reference = json.loads(TASK_DATA.read_text(encoding="utf-8"))["answer"]
    parsed, correct = grade(read_answer(ANSWER_FILE), reference)

    result = {"reference": reference, "extracted": parsed, "correct": correct}
    LOGS_DIR.mkdir(parents=True, exist_ok=True)
    (LOGS_DIR / "result.json").write_text(json.dumps(result) + "\n", encoding="utf-8")
    (LOGS_DIR / "reward.txt").write_text(f"{int(correct)}\n", encoding="utf-8")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
