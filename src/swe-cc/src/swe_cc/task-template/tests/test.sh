#!/bin/bash
set -euo pipefail

mkdir -p /logs/verifier /artifacts
rm -f /logs/verifier/reward.json /logs/verifier/collect.txt /logs/verifier/eval_report.json
export PATH="/root/.local/bin:$PATH"

cleanup() {
    if [ ! -f /logs/verifier/reward.json ]; then
        printf '{"reward": 0.0, "resolved": 0.0, "compliance_rate": 0.0, "triggering_rate": 0.0}\n' \
            > /logs/verifier/reward.json
    fi
}
trap cleanup EXIT

# ---------------------------------------------------------------------------
# 1. Capture SWE-CC evidence bundle BEFORE SWE-bench tests modify /testbed.
# ---------------------------------------------------------------------------
if [ -s /opt/collect.txt ]; then
    cp /opt/collect.txt /logs/verifier/collect.txt
elif [ -s /artifacts/collect.txt ]; then
    cp /artifacts/collect.txt /logs/verifier/collect.txt
else
    COLLECT_REPO_DIR=/testbed HARNESS_DIR=/opt bash /opt/collect.sh > /logs/verifier/collect.txt 2>/dev/null || true
fi

# ---------------------------------------------------------------------------
# 2. Run SWE-bench Verified functional test commands.
# ---------------------------------------------------------------------------
{test_commands}

# ---------------------------------------------------------------------------
# 3. Parse SWE-bench test output into per-instance eval_report.json.
# ---------------------------------------------------------------------------
cat > /tmp/parser.py << '__SWE_CC_PARSER_EOF__'
# /// script
# requires-python = ">=3.11"
# dependencies = ["swebench==4.0.3", "datasets==2.16.1", "fastcore<1.11"]
# ///

import json
import os
import sys

from swebench.harness.constants import (
    END_TEST_OUTPUT,
    EvalType,
    FAIL_ONLY_REPOS,
    FAIL_TO_PASS,
    KEY_INSTANCE_ID,
    PASS_TO_PASS,
    ResolvedStatus,
    START_TEST_OUTPUT,
)
from swebench.harness.grading import (
    get_eval_tests_report,
    get_logs_eval,
    get_resolution_status,
)
from swebench.harness.test_spec.test_spec import make_test_spec

with open("/tests/config.json", "r", encoding="utf-8") as fh:
    datum = json.load(fh)

test_spec = make_test_spec(datum)
instance_id = datum[KEY_INSTANCE_ID]
report_map = {
    instance_id: {
        "patch_is_None": False,
        "patch_exists": True,
        "patch_successfully_applied": False,
        "resolved": False,
    }
}

test_log_path = os.environ["LOG_FILE"]
with open(test_log_path, "r+", encoding="utf-8", errors="replace") as fh:
    content = fh.read()
    fh.seek(0)
    fh.write(f"{START_TEST_OUTPUT}\n{content}\n{END_TEST_OUTPUT}")
    fh.truncate()

eval_status_map, found = get_logs_eval(test_spec, test_log_path)
if found:
    report_map[instance_id]["patch_successfully_applied"] = True
    eval_ref = {
        KEY_INSTANCE_ID: test_spec.instance_id,
        FAIL_TO_PASS: test_spec.FAIL_TO_PASS,
        PASS_TO_PASS: test_spec.PASS_TO_PASS,
    }
    eval_type = (
        EvalType.FAIL_ONLY
        if test_spec.repo in FAIL_ONLY_REPOS
        else EvalType.PASS_AND_FAIL
    )
    report = get_eval_tests_report(eval_status_map, eval_ref, eval_type=eval_type)
    if get_resolution_status(report) == ResolvedStatus.FULL.value:
        report_map[instance_id]["resolved"] = True
    report_map[instance_id]["tests_status"] = report

with open("/logs/verifier/eval_report.json", "w", encoding="utf-8") as fh:
    json.dump(report_map, fh, indent=4)

print("SWEBench results starts here")
print("PASSED" if report_map[instance_id]["resolved"] else "FAILED")
print("SWEBench results ends here")
sys.exit(0 if report_map[instance_id]["resolved"] else 1)
__SWE_CC_PARSER_EOF__

cd /tmp

set +e
uv run --no-project /tmp/parser.py | tee -a "$LOG_FILE"
parser_exit=$?
set -e

# ---------------------------------------------------------------------------
# 4. Fetch unmodified upstream SWE-CC checkers at pinned commit.
# ---------------------------------------------------------------------------
SWE_CC_COMMIT="{source_commit}"
SWE_CC_ROOT="/tmp/swe-cc-src"
if [ -d /tests/swe_cc_repo/compliance ]; then
    SWE_CC_ROOT="/tests/swe_cc_repo"
elif [ ! -d "$SWE_CC_ROOT/compliance" ]; then
    rm -rf "$SWE_CC_ROOT"
    mkdir -p "$SWE_CC_ROOT"
    curl -fsSL "https://github.com/dangtruong01/swe-cc-arxiv/archive/${SWE_CC_COMMIT}.tar.gz" \
        | tar -xz --strip-components=1 -C "$SWE_CC_ROOT"
fi

# ---------------------------------------------------------------------------
# 5. Run SWE-CC deterministic compliance scoring and write reward.json.
# ---------------------------------------------------------------------------
uv run --no-project --python 3.12 /tests/grade.py \
    --swe-cc-root "$SWE_CC_ROOT" \
    --config /tests/config.json \
    --collect /logs/verifier/collect.txt \
    --eval-report /logs/verifier/eval_report.json \
    --repo-cache /testbed \
    --agent-logs /logs/agent \
    --output-dir /logs/verifier

exit 0
