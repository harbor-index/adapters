"""SWE-bench Pro test wrapper and offline fallback scripts for RealSWE."""

from __future__ import annotations

import re
import shlex


def build_pro_test_sh() -> str:
    """Render tests/test.sh for a SWE-bench Pro task.

    Follows official ScaleAI SWE-bench Pro execution semantics (gold test
    checkout from `before_repo_set_cmd` + `/tests/run_script.sh` +
    `/tests/parser.py`), then delegates final grading and atomic reward
    writing to `/tests/verify.py` without masking verifier crashes.
    """
    return """#!/bin/bash
set -euo pipefail

LOG_DIR="${HARBOR_LOG_DIR:-/logs/verifier}"  # default: /logs/verifier/reward.txt
mkdir -p "$LOG_DIR"
# Clear stale reward files; never pre-seed 0 or mask verifier infra crashes.
rm -f "$LOG_DIR/reward.txt" "$LOG_DIR/reward.json"

cd /app 2>/dev/null || cd /testbed 2>/dev/null || { echo "verify: neither /app nor /testbed exists" >&2; exit 1; }

# Checkout gold test files (last line of before_repo_set_cmd) or apply test_patch.diff.
GOLD_CHECKOUT="$(python3 -c '
import json
with open("/tests/spec.json", encoding="utf-8") as f:
    spec = json.load(f)
cmd = (spec.get("before_repo_set_cmd") or "").strip()
if cmd:
    print(cmd.splitlines()[-1])
')"

if [ -n "$GOLD_CHECKOUT" ]; then
    echo "realswe: running gold test checkout: $GOLD_CHECKOUT"
    eval "$GOLD_CHECKOUT"
elif [ -s /tests/test_patch.diff ]; then
    git apply --check /tests/test_patch.diff
    git apply /tests/test_patch.diff
fi

TEST_FILES="$(python3 -c '
import json
with open("/tests/spec.json", encoding="utf-8") as f:
    spec = json.load(f)
files = spec.get("selected_test_files_to_run") or []
if files:
    print(",".join(files))
')"

STDOUT_LOG="$LOG_DIR/run-script-stdout.txt"
STDERR_LOG="$LOG_DIR/run-script-stderr.txt"
PRO_OUT="$LOG_DIR/pro-output.json"
rm -f "$STDOUT_LOG" "$STDERR_LOG" "$PRO_OUT"

# Run test suite (non-zero test failure is genuine score 0, not an infra crash).
set +e
if [ -n "$TEST_FILES" ]; then
    bash /tests/run_script.sh "$TEST_FILES" > "$STDOUT_LOG" 2> "$STDERR_LOG"
else
    bash /tests/run_script.sh > "$STDOUT_LOG" 2> "$STDERR_LOG"
fi
RUN_RC=$?
set -e
echo "realswe: run_script.sh exited with code $RUN_RC"

# Run official parser; crash or missing output is a verifier infra error.
python3 /tests/parser.py "$STDOUT_LOG" "$STDERR_LOG" "$PRO_OUT"
[ -f "$PRO_OUT" ] || { echo "verify: parser.py did not produce $PRO_OUT" >&2; exit 1; }

python3 /tests/verify.py 2>&1 | tee "$LOG_DIR/verify-output.txt"
"""


def build_pro_fallback_run_script(spec: dict) -> str:
    """Language-aware offline fallback `run_script.sh` (used when `--no-pro-scripts`)."""
    lang = (spec.get("repo_language") or "python").lower()
    f2p = list(spec.get("fail_to_pass") or [])
    p2p = list(spec.get("pass_to_pass") or [])
    all_tests = f2p + p2p
    selected = list(spec.get("selected_test_files_to_run") or [])

    if lang in ("go", "golang"):
        if all_tests and all(t.startswith(("Test", "Fuzz")) for t in all_tests):
            pat = "^(" + "|".join(re.escape(t) for t in all_tests) + ")$"
            cmd = f"go test -run {shlex.quote(pat)} ./... -v"
        elif selected:
            cmd = "go test " + " ".join(shlex.quote(s) for s in selected) + " -v"
        else:
            cmd = "go test ./... -v"
    elif lang in ("js", "ts", "javascript", "typescript"):
        app_dir = None
        rel_path = None
        for path in selected:
            if path.startswith(("applications/", "packages/")):
                parts = path.split("/", 2)
                if len(parts) >= 2:
                    app_dir = f"{parts[0]}/{parts[1]}"
                    rel_path = parts[2] if len(parts) > 2 else path
                    break
        if app_dir and rel_path:
            cmd = f"cd /app/{shlex.quote(app_dir)} && npm test -- {shlex.quote(rel_path)}"
        elif all_tests and all(" | " in t for t in all_tests):
            files = list(dict.fromkeys(t.split(" | ")[0].strip() for t in all_tests))
            quoted = " ".join(shlex.quote(f) for f in files)
            cmd = (
                f"npx jest --verbose --silent --maxWorkers=1 --forceExit {quoted} "
                f"|| npx mocha {quoted}"
            )
        elif selected:
            quoted = " ".join(shlex.quote(s) for s in selected)
            cmd = f"npx jest --verbose --silent --maxWorkers=1 --forceExit {quoted} || npm test"
        else:
            cmd = "npm test"
    else:
        targets = selected or all_tests
        if targets:
            cmd = "python3 -m pytest -rA -v " + " ".join(shlex.quote(t) for t in targets)
        else:
            cmd = "python3 -m pytest -rA -v"

    return f"""#!/bin/bash
set -uo pipefail
{cmd}
"""


def build_pro_fallback_parser_py() -> str:
    """Stdlib fallback `parser.py` emitting `{"tests": [{"name": ..., "status": ...}]}`."""
    return '''#!/usr/bin/env python3
"""Fallback multi-language test parser for RealSWE Pro offline mode."""

import json
import re
import sys
from pathlib import Path


def parse_text(text: str) -> list[dict]:
    found: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        # pytest -rA / verbose
        m = re.match(r"^(PASSED|FAILED|ERROR|XFAIL|XPASS)\\s+(\\S+)", s)
        if m:
            st = "PASSED" if m.group(1) in ("PASSED", "XPASS") else "FAILED"
            found[m.group(2)] = st
            continue
        m = re.match(r"^(\\S+::\\S+)\\s+(PASSED|FAILED|ERROR)\\b", s)
        if m:
            found[m.group(1)] = "PASSED" if m.group(2) == "PASSED" else "FAILED"
            continue
        # go test -v
        m = re.match(r"^---\\s+(PASS|FAIL):\\s+(\\S+)", s)
        if m:
            found[m.group(2)] = "PASSED" if m.group(1) == "PASS" else "FAILED"
            continue
    return [{"name": k, "status": v} for k, v in found.items()]


def main() -> int:
    if len(sys.argv) != 4:
        print("Usage: parser.py <stdout_log> <stderr_log> <output_json>", file=sys.stderr)
        return 2
    stdout_text = Path(sys.argv[1]).read_text(encoding="utf-8", errors="replace")
    stderr_text = Path(sys.argv[2]).read_text(encoding="utf-8", errors="replace")
    tests = parse_text(stdout_text + "\\n" + stderr_text)
    Path(sys.argv[3]).write_text(
        json.dumps({"tests": tests}, indent=2) + "\\n", encoding="utf-8"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
'''
