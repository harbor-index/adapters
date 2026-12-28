"""Re-render with fresh verifier inputs and pinned upstream scoring functions."""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, "/tests/runtime")
TASK = json.loads(Path("/tests/task.json").read_text())
os.environ["BENCH_APP"] = TASK["app"]
os.environ["BENCH_SET"] = "bench_b1_" + TASK["app"]
import ops
from make_pilot import passed
from render_program import load_program
from score import de, lab


def main():
    logs = Path("/logs/verifier")
    logs.mkdir(parents=True, exist_ok=True)
    reward = logs / "reward.txt"
    reward.unlink(missing_ok=True)
    task = TASK
    submission = Path("/workspace/task/program.json")
    try:
        program, violations = load_program(submission, task["allowed_modules"])
    except (OSError, ValueError, TypeError, AttributeError) as error:
        (logs / "metrics.json").write_text(json.dumps({"pass": False, "submission_error": str(error)}))
        reward.write_text("0\n")
        return
    reference = Path("/tests/reference")
    output = logs / "final_rerender.png"
    # Rendering failures remain infrastructure errors, not silently recorded model failures.
    ops.render(reference / task["source_file"], program, output)
    target = lab(reference / "target.png")
    initial_de = de(lab(reference / "start.png"), target)
    final_de = de(lab(output), target)
    metrics = {"pass": bool(passed(final_de, initial_de)), "de00": final_de,
               "start_target_de00": initial_de, "closeness": 1 - final_de / initial_de,
               "violations": violations}
    (logs / "metrics.json").write_text(json.dumps(metrics, indent=2) + "\n")
    reward.write_text("1\n" if metrics["pass"] else "0\n")
    print(json.dumps(metrics))


if __name__ == "__main__":
    main()
