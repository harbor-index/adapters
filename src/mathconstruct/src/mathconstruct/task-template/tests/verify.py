"""Harbor verifier for a single MathConstruct problem instance.

Runs under `python3 -I` (isolated mode) so files placed in `/workspace` by an
agent cannot shadow stdlib, third-party math libraries, or the vendored
upstream MathConstruct verifier under `/tests/verifier_pkg`.
"""

from __future__ import annotations

import importlib
import json
import sys
from pathlib import Path

VERIFIER_PKG_DIR = Path("/tests/verifier_pkg")
SPEC_PATH = Path("/tests/problem_spec.json")
ANSWER_PATH = Path("/workspace/answer.txt")
REWARD_PATH = Path("/logs/verifier/reward.txt")
DETAILS_PATH = Path("/logs/verifier/details.json")
MAX_ANSWER_BYTES = 10 * 1024 * 1024  # 10 MiB hard cap against DoS/bloat


def _write_result(reward: int, payload: dict) -> None:
    REWARD_PATH.parent.mkdir(parents=True, exist_ok=True)
    REWARD_PATH.write_text(f"{reward}\n", encoding="utf-8")
    DETAILS_PATH.write_text(
        json.dumps(payload, indent=2, default=str) + "\n",
        encoding="utf-8",
    )


def main() -> int:
    spec = json.loads(SPEC_PATH.read_text(encoding="utf-8"))
    base_payload = {
        "task_id": spec["task_id"],
        "problem_name": spec["problem_name"],
        "variation_index": spec["variation_index"],
        "is_correct": False,
        "details": "",
        "answer_bytes": 0,
    }

    if not ANSWER_PATH.exists():
        base_payload["details"] = "Missing /workspace/answer.txt"
        _write_result(0, base_payload)
        print(base_payload["details"])
        return 0

    if ANSWER_PATH.is_symlink() or not ANSWER_PATH.is_file():
        base_payload["details"] = "Invalid /workspace/answer.txt (must be a regular file)"
        _write_result(0, base_payload)
        print(base_payload["details"])
        return 0

    size = ANSWER_PATH.stat().st_size
    base_payload["answer_bytes"] = size
    if size == 0:
        base_payload["details"] = "Empty /workspace/answer.txt"
        _write_result(0, base_payload)
        print(base_payload["details"])
        return 0

    if size > MAX_ANSWER_BYTES:
        base_payload["details"] = f"/workspace/answer.txt exceeds {MAX_ANSWER_BYTES} bytes ({size})"
        _write_result(0, base_payload)
        print(base_payload["details"])
        return 0

    answer_text = ANSWER_PATH.read_text(encoding="utf-8", errors="replace").strip()
    if not answer_text:
        base_payload["details"] = "Whitespace-only /workspace/answer.txt"
        _write_result(0, base_payload)
        print(base_payload["details"])
        return 0

    sys.path.insert(0, str(VERIFIER_PKG_DIR))
    module = importlib.import_module(spec["module_name"])
    problem_cls = getattr(module, spec["class_name"])
    problem = problem_cls(**spec["param_values"])

    # Upstream Problem.parse_and_check inspects message dicts for assistant content.
    query = [{"role": "assistant", "content": answer_text}]
    _, is_correct, details = problem.parse_and_check(query)
    passed = bool(is_correct)

    base_payload["is_correct"] = passed
    base_payload["details"] = str(details)
    _write_result(1 if passed else 0, base_payload)
    print(f"[{spec['task_id']}] is_correct={passed} details={details}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
