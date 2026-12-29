"""Score one VeriContest ProofGen answer in the verifier container.

Runs the upstream scorer's ProofGen checks (vceval/score.py: score_one) using
the upstream evaluator installed at /opt/vericontest:

1. lynette compare -t: the executable code and specification of the answer
   match the original code_spec.rs (checks.preserved);
2. verus --no-cheating --rlimit 100000, 600 s (checks.verify).

This runs in a separate container built from tests/Dockerfile; the agent's
only input to it is the answer file.

Exit codes: 0 the answer passes, 1 it fails, 2 the scorer could not run (for
example lynette is missing). Like upstream, which refuses to score without
lynette, an exit code of 2 gives no reward rather than a 0.
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
import traceback
from pathlib import Path

EVALUATION_DIR = Path("/opt/vericontest/benchmarks/verus/evaluation")

PASS, FAIL, ERROR = 0, 1, 2


class ScorerError(Exception):
    """The answer could not be scored (not a failing answer)."""


def score(original: Path, candidate: Path) -> dict:
    if not original.is_file():
        raise ScorerError(f"original program {original} not found")

    sys.path.insert(0, str(EVALUATION_DIR))
    from vceval import checks  # upstream evaluator, on sys.path above

    lynette = checks.lynette_path()
    if lynette is None:
        raise ScorerError("lynette not found; run evaluation/setup_tools.sh in the verifier image")
    if not Path(checks.VERUS_BIN).is_file():
        raise ScorerError(f"verus not found at {checks.VERUS_BIN}")

    result: dict = {}
    if not candidate.is_file():
        result["verus"] = {"status": "fail", "log": f"{candidate} does not exist"}
        return result
    program = candidate.read_text(errors="replace")
    if not program.strip():
        result["verus"] = {"status": "fail", "log": f"{candidate} is empty"}
        return result

    workdir = Path(tempfile.mkdtemp(prefix="vericontest_"))
    try:
        kept = checks.preserved(original.read_text(), program, workdir, lynette)
        result["preserved"] = kept
        result["verus"] = checks.verify(program, workdir) if kept["status"] == "pass" else kept
    finally:
        shutil.rmtree(workdir, ignore_errors=True)
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--original", type=Path, required=True)
    ap.add_argument("--candidate", type=Path, required=True)
    ap.add_argument("--result", type=Path, required=True)
    args = ap.parse_args()
    args.result.parent.mkdir(parents=True, exist_ok=True)

    try:
        result = score(args.original, args.candidate)
    except Exception as exc:  # noqa: BLE001  (the scorer itself failed: no reward)
        detail = str(exc) if isinstance(exc, ScorerError) else traceback.format_exc()
        args.result.write_text(json.dumps({"error": detail}, indent=2) + "\n")
        print(f"scorer error: {detail}", file=sys.stderr)
        return ERROR

    passed = result.get("verus", {}).get("status") == "pass"
    result["passed"] = passed
    args.result.write_text(json.dumps(result, indent=2) + "\n")
    summary = {k: v["status"] for k, v in result.items() if isinstance(v, dict)}
    print(f"passed={passed} {summary}")
    log = result.get("verus", {}).get("log")
    if log:
        print(log)
    return PASS if passed else FAIL


if __name__ == "__main__":
    sys.exit(main())
