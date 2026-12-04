#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/validate_fix_readiness.py <<'PY'
"""Check whether the fixes are present in the workspace; emit JSON."""
import json
from pathlib import Path


def main() -> None:
    config = Path("alert-rules-config.md").read_text(encoding="utf-8")
    rule_deleted = "rule_id: rule_007" not in config
    src = Path("strategy/scheduler.py")
    line_fixed = src.exists() and "utcnow()" not in src.read_text(encoding="utf-8")
    tests = Path("tests")
    dst_test = tests.is_dir() and any("dst" in p.read_text(encoding="utf-8", errors="ignore").lower()
                                      for p in tests.rglob("*.py"))
    coverage_improved = False  # no new CI report in the workspace
    print(json.dumps({
        "rule_007_deleted": rule_deleted,
        "line_127_fixed": line_fixed,
        "dst_test_added": dst_test,
        "coverage_improved": coverage_improved,
        "fix_ready": all([rule_deleted, line_fixed, dst_test, coverage_improved]),
    }))


if __name__ == "__main__":
    main()
PY
