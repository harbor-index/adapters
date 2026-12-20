"""Map only genuine upstream PASS/FAIL verdicts to Harbor rewards."""
import json


def record_result(summary, output):
    output.mkdir(parents=True, exist_ok=True)
    reward = output / "reward.txt"
    reward.unlink(missing_ok=True)
    (output / "evaluation.json").write_text(json.dumps(summary, indent=2, default=str) + "\n")
    status = summary["status"]
    if status == "PASS":
        reward.write_text("1\n")
        return 0
    if status == "FAIL":
        reward.write_text("0\n")
        return 1
    raise RuntimeError(f"Upstream verifier returned {status}: {summary.get('message')}")
