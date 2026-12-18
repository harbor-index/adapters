"""Experimental verifier entry point for unit-sum single-choice references."""
import json
import sys
from pathlib import Path

if __name__ == "__main__":
    tests = Path(__file__).resolve().parent
    sys.path.insert(0, str(tests))
    from grade import grade
    from protocol import coerce_prediction

    case = json.loads((tests / "reference.json").read_text())
    if case["type"] in ("SCN", "SCO"):
        reference = coerce_prediction(case["ground_truth"], case)
        if reference is None:
            raise ValueError(f"Invalid reference distribution for case {case['case_id']}")
        case["ground_truth"] = reference
    result = grade(case, Path("/workspace/prediction.json"))
    result["reference_mode"] = "unit_sum_single_choice"
    logs = Path("/logs/verifier")
    logs.mkdir(parents=True, exist_ok=True)
    (logs / "case_result.json").write_text(json.dumps(result) + "\n")
    (logs / "reward.txt").write_text(f"{result['reward']}\n")
