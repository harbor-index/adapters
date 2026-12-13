"""Score one VeriContest ProofGen answer inside the task container.

Runs the upstream scorer's ProofGen checks (vceval/score.py: score_one) using
the upstream evaluator installed at /opt/vericontest:

1. lynette compare -t: the executable code and specification of the answer
   match the original code_spec.rs (checks.preserved);
2. verus --no-cheating --rlimit 100000, 600 s (checks.verify).

Before scoring, the Verus toolchain and evaluator files are checked against
the SHA-256 manifest written by the adapter, so an agent cannot pass by
replacing them.

Exit code 0 means the answer passes; any other code means it fails.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
import tempfile
from pathlib import Path

EVALUATION_DIR = Path("/opt/vericontest/benchmarks/verus/evaluation")


def check_manifest(manifest: Path) -> list[str]:
    """Files whose SHA-256 differs from the manifest (or that are missing)."""
    bad = []
    for line in manifest.read_text().splitlines():
        if not line.strip():
            continue
        digest, path = line.split(maxsplit=1)
        p = Path(path)
        try:
            actual = hashlib.sha256(p.read_bytes()).hexdigest()
        except OSError:
            bad.append(f"{path} (missing)")
            continue
        if actual != digest:
            bad.append(path)
    return bad


def score(original: Path, candidate: Path, manifest: Path) -> dict:
    result: dict = {"toolchain": {"status": "pass"}}

    modified = check_manifest(manifest)
    if modified:
        result["toolchain"] = {"status": "fail", "modified": modified}
        return result

    if not candidate.is_file():
        result["verus"] = {"status": "fail", "log": f"{candidate} does not exist"}
        return result
    program = candidate.read_text(errors="replace")
    if not program.strip():
        result["verus"] = {"status": "fail", "log": f"{candidate} is empty"}
        return result

    sys.path.insert(0, str(EVALUATION_DIR))
    from vceval import checks  # noqa: E402  (upstream evaluator)

    lynette = checks.lynette_path()
    if lynette is None:
        result["verus"] = {"status": "error", "log": "lynette not found"}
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
    ap.add_argument("--toolchain-manifest", type=Path, required=True)
    ap.add_argument("--result", type=Path, required=True)
    args = ap.parse_args()

    result = score(args.original, args.candidate, args.toolchain_manifest)
    passed = result["toolchain"]["status"] == "pass" and result.get("verus", {}).get("status") == "pass"
    result["passed"] = passed

    args.result.parent.mkdir(parents=True, exist_ok=True)
    args.result.write_text(json.dumps(result, indent=2) + "\n")
    summary = {k: v["status"] for k, v in result.items() if isinstance(v, dict)}
    print(f"passed={passed} {summary}")
    log = result.get("verus", {}).get("log")
    if log:
        print(log)
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
