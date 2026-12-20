import json
import sys
from pathlib import Path

# Load the trusted notebook functions from the verifier directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from protocol import coerce_prediction, summarize_case


def grade(case, path):
    try:
        raw = json.loads(path.read_text())
    except (OSError, UnicodeError, ValueError, RecursionError):
        raw = None
    try:
        prediction = coerce_prediction(raw.get("values"), case) if isinstance(raw, dict) else None
    except OverflowError:
        prediction = None
    valid = prediction is not None
    return summarize_case(case, [prediction] if valid else [], int(not valid))


if __name__ == "__main__":
    case = json.loads(Path("/tests/reference.json").read_text())
    result = grade(case, Path("/workspace/prediction.json"))
    logs = Path("/logs/verifier")
    logs.mkdir(exist_ok=True, parents=True)
    (logs / "case_result.json").write_text(json.dumps(result) + "\n")
    (logs / "reward.txt").write_text(f"{result['reward']}\n")
