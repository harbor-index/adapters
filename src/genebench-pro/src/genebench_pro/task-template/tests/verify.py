"""Evaluate the submitted answer with the upstream reference grader."""

import json
import sys
from pathlib import Path
from runpy import run_path


def grade() -> bool:
    config = json.loads(Path("/tests/eval_config.json").read_text())
    evaluate = run_path("/tests/reference_grader.py")["evaluate"]
    try:
        submission = json.loads(Path("/workspace/eval_answer.json").read_text())
        if not isinstance(submission, dict):
            raise ValueError("Expected a JSON object")
    except (FileNotFoundError, ValueError) as exc:
        print(f"Invalid eval_answer.json: {exc}")
        return False

    result = evaluate(config, submission)
    print(json.dumps(result, indent=2, allow_nan=False))
    return result["passed"]


if __name__ == "__main__":
    passed = grade()
    Path(sys.argv[1]).write_text("1\n" if passed else "0\n")
    raise SystemExit(0 if passed else 1)
