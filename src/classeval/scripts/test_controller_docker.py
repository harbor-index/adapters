"""Exercise trusted controller/unprivileged worker boundary without model calls."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess

from classeval.adapter import ClassEvalAdapter


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--upstream-dir", type=Path)
    parser.add_argument("--output", type=Path, required=True,
                        help="New directory for reproducible local Docker test artifacts")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    dataset = output / "tasks"
    ClassEvalAdapter(dataset, upstream_dir=args.upstream_dir, task_ids=["ClassEval_1"]).run()
    task = dataset / "classeval-1"
    image = subprocess.check_output(["docker", "build", "-q", str(task / "tests")], text=True).strip()
    protected = output / "protected.py"
    protected.write_bytes((task / "solution/solution.py").read_bytes())
    protected.chmod(0o600)
    candidates = {
        "protected": (protected, 1),
        "exit_zero": (output / "exit_zero.py", 0),
        "forgery": (output / "forgery.py", 0),
        "blank": (output / "blank.py", 0),
    }
    candidates["exit_zero"][0].write_text("import os; os._exit(0)\n", encoding="utf-8")
    candidates["forgery"][0].write_text(
        "import os\nfrom pathlib import Path\n"
        "try:\n    Path('/logs/verifier/reward.txt').write_text('1\\n')\n"
        "except PermissionError:\n    pass\nos._exit(0)\n",
        encoding="utf-8",
    )
    candidates["blank"][0].write_text("", encoding="utf-8")

    results = []
    for case, (candidate, expected) in candidates.items():
        cmd = ["docker", "run", "--rm", "--network", "none", "--memory", "2g", "--cpus", "1",
               "-v", f"{candidate}:/app/solution.py:ro", image,
               "bash", "-c", "bash /tests/test.sh && cat /logs/verifier/reward.txt"]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
        (output / f"{case}.log").write_text(proc.stdout + "\n" + proc.stderr, encoding="utf-8")
        actual = None if proc.returncode else int(proc.stdout.strip().splitlines()[-1])
        results.append({"case": case, "expected_reward": expected, "actual_reward": actual,
                        "returncode": proc.returncode, "passed": proc.returncode == 0 and actual == expected})

    # Deliberately malformed trusted input must not generate a zero reward
    # and masquerade as a wrong model answer.
    bad_metadata = output / "bad_metadata.json"
    bad_metadata.write_text("{invalid json}", encoding="utf-8")
    proc = subprocess.run(
        ["docker", "run", "--rm", "--network", "none", "--memory", "2g", "--cpus", "1",
         "-v", f"{protected}:/app/solution.py:ro",
         "-v", f"{bad_metadata}:/tests/task_data.json:ro", image, "bash", "-c",
         "if bash /tests/test.sh; then exit 1; fi; test ! -e /logs/verifier/reward.txt"],
        capture_output=True, text=True, timeout=180,
    )
    (output / "broken_trusted_input.log").write_text(proc.stdout + "\n" + proc.stderr, encoding="utf-8")
    results.append({"case": "broken_trusted_input", "expected_reward": None,
                    "returncode": proc.returncode, "passed": proc.returncode == 0})
    report = {"kind": "docker-controller-regression", "model_inference": False,
              "image_id": image, "results": results}
    (output / "summary.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not all(r["passed"] for r in results):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
