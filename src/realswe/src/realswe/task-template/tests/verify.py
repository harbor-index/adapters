#!/usr/bin/env python3
"""RealSWE offline stdlib verifier: grades Verified raw logs or Pro output.json.

Error-handling contract (Harbor Contract v1):
  - Genuine test pass: writes reward.json ({"reward": 1.0}) + reward.txt ("1\\n")
    atomically and exits 0.
  - Genuine test failure (tests executed, one or more FAIL_TO_PASS or
    PASS_TO_PASS tests did not pass): writes reward.json ({"reward": 0.0}) +
    reward.txt ("0\\n") atomically and exits 0.
  - Verifier infrastructure failure (missing/corrupt spec.json, empty
    fail_to_pass, missing raw-test-output.txt / pro-output.json, unsupported
    parser, malformed JSON, or OSError writing either reward file): removes
    BOTH reward.json and reward.txt and exits non-zero so Harbor records an
    infrastructure error rather than a bogus score.
"""

from __future__ import annotations

import json
import math
import os
import re
import sys
from pathlib import Path

LOG_DIR = Path(os.environ.get("HARBOR_LOG_DIR") or "/logs/verifier")
SPEC_PATH = Path(__file__).resolve().parent / "spec.json"

BEGIN_MARKER = "<<<REALSWE-TEST-LOG-BEGIN>>>"
END_MARKER = "<<<REALSWE-TEST-LOG-END>>>"
RECORD_MARKER = "<<<REALSWE-RECORDS>>>"
SUMMARY_PREFIX = "REALSWE-SUMMARY "
ALLOWED_STATUSES = ("PASSED", "FAILED")


def _reject_constant(name: str):
    raise ValueError(f"non-finite constant in JSON: {name}")


def _finite_reward(value) -> float:
    reward = float(value)
    if not math.isfinite(reward):
        raise ValueError(f"non-finite reward: {value!r}")
    return min(1.0, max(0.0, reward))


def write_reward_pair(reward: float, detail: dict | None = None) -> None:
    """Write numeric-only reward.json + reward.txt; clean up both on OSError."""
    reward = _finite_reward(reward)
    payload = {"reward": float(reward)}
    reward_json = LOG_DIR / "reward.json"
    reward_txt = LOG_DIR / "reward.txt"
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    try:
        reward_json.write_text(json.dumps(payload, indent=1) + "\n", encoding="utf-8")
        reward_txt.write_text(f"{int(reward)}\n", encoding="utf-8")
    except OSError:
        for p in (reward_json, reward_txt):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        raise
    out = {"reward": float(reward)}
    if detail:
        out.update(detail)
    print(json.dumps(out, indent=1))


# --------------------------------------------------------------------------- #
# Pure-stdlib Verified log parsers (mirrors swebench.harness.log_parsers)
# --------------------------------------------------------------------------- #

_PYTEST_SUMMARY_RE = re.compile(
    r"^(PASSED|FAILED|ERROR|XFAIL|XPASS|SKIPPED)\s+(\S+?)(?:\s+-\s+.*)?$"
)
_PYTEST_VERBOSE_RE = re.compile(
    r"^(\S+::\S+)\s+(PASSED|FAILED|ERROR|XFAIL|XPASS|SKIPPED)(?:\s+\[.*\])?$"
)


def parse_pytest_log(text: str) -> dict[str, str]:
    """Parse `pytest -rA` / verbose output into {test_id: PASSED|FAILED}."""
    results: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        m = _PYTEST_SUMMARY_RE.match(s)
        if m:
            raw_status, test_id = m.group(1), m.group(2)
            results[test_id] = "PASSED" if raw_status in ("PASSED", "XPASS") else "FAILED"
            continue
        m = _PYTEST_VERBOSE_RE.match(s)
        if m:
            test_id, raw_status = m.group(1), m.group(2)
            results[test_id] = "PASSED" if raw_status in ("PASSED", "XPASS") else "FAILED"
    return results


_DJANGO_LINE_RE = re.compile(
    r"^(.+?)\s+\.\.\.\s+(ok|FAIL|ERROR|skipped.*|expected failure|unexpected success)\s*$"
)
_DJANGO_DOCSTRING_NEXT_RE = re.compile(
    r"^(\S+\s+\([^)]+\))\s*$"
)


def parse_django_log(text: str) -> dict[str, str]:
    """Parse `./tests/runtests.py --verbosity 2` output into {test_id: status}."""
    results: dict[str, str] = {}
    lines = text.splitlines()
    pending_test: str | None = None
    for line in lines:
        s = line.strip()
        if not s:
            continue
        m = _DJANGO_LINE_RE.match(s)
        if m:
            lhs, status_str = m.group(1).strip(), m.group(2)
            test_id = pending_test if (pending_test and "(" not in lhs) else lhs
            pending_test = None
            results[test_id] = (
                "PASSED" if status_str in ("ok", "expected failure") else "FAILED"
            )
            continue
        if _DJANGO_DOCSTRING_NEXT_RE.match(s):
            pending_test = s
        elif not s.startswith(("=", "-", "Creating", "Destroying", "Testing", "System check")):
            # Multi-line docstring between test name and `... ok`: keep pending_test
            pass
    return results


_SYMPY_LINE_RE = re.compile(r"^(test_\S+)\s+(ok|F|E|X|f|s|w)\b")


def parse_sympy_log(text: str) -> dict[str, str]:
    """Parse `bin/test -C --verbose` output into {test_id: status}."""
    results: dict[str, str] = {}
    for line in text.splitlines():
        s = line.strip()
        m = _SYMPY_LINE_RE.match(s)
        if m:
            test_id, code = m.group(1), m.group(2)
            results[test_id] = "PASSED" if code == "ok" else "FAILED"
    return results


VERIFIED_PARSERS = {
    "pytest": parse_pytest_log,
    "django": parse_django_log,
    "sympy": parse_sympy_log,
}


def parse_pro_output(path: Path) -> dict[str, str]:
    """Parse SWE-bench Pro parser.py output JSON into {test_id: PASSED|FAILED}."""
    data = json.loads(
        path.read_text(encoding="utf-8-sig"),
        parse_constant=_reject_constant,
    )
    if not isinstance(data, dict) or not isinstance(data.get("tests"), list):
        raise ValueError("pro-output.json missing 'tests' list")
    results: dict[str, str] = {}
    for item in data["tests"]:
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        status = item.get("status")
        if isinstance(name, str) and name.strip():
            results[name] = "PASSED" if status == "PASSED" else "FAILED"
    return results


# --------------------------------------------------------------------------- #
# Framed log emission & adversarial anti-spoofing parser
# --------------------------------------------------------------------------- #

def format_framed_log(records: dict[str, str], raw: str = "") -> str:
    """Emit BEGIN/raw/RECORDS/SUMMARY/END framed log."""
    passed = sum(1 for v in records.values() if v == "PASSED")
    failed = sum(1 for v in records.values() if v == "FAILED")
    lines = [BEGIN_MARKER]
    if raw:
        lines.append(raw.rstrip("\n"))
    lines.append(RECORD_MARKER)
    for test_id in sorted(records):
        lines.append(json.dumps({"test": test_id, "status": records[test_id]}))
    lines.append(SUMMARY_PREFIX + json.dumps({"PASSED": passed, "FAILED": failed}))
    lines.append(END_MARKER)
    return "\n".join(lines) + "\n"


def parse_framed_log(text: str) -> tuple[dict[str, str], dict]:
    """Parse a framed log strictly; any tampering raises ValueError."""
    lines = text.splitlines()
    if lines and lines[0].startswith("\ufeff"):
        lines[0] = lines[0].lstrip("\ufeff")
    begin = next((i for i, ln in enumerate(lines) if ln.strip() == BEGIN_MARKER), None)
    end = next(
        (i for i, ln in enumerate(lines) if ln.strip() == END_MARKER and begin is not None and i > begin),
        None,
    )
    rec_idx = next(
        (i for i, ln in enumerate(lines) if ln.strip() == RECORD_MARKER and begin is not None and i > begin),
        None,
    )
    if begin is None or end is None or rec_idx is None or not (begin < rec_idx < end):
        raise ValueError("missing/out-of-order log frame markers")
    records: dict[str, str] = {}
    counts = {"PASSED": 0, "FAILED": 0}
    summary: dict | None = None
    for ln in lines[rec_idx + 1 : end]:
        stripped = ln.strip()
        if not stripped:
            continue
        if stripped.startswith(SUMMARY_PREFIX):
            if summary is not None:
                raise ValueError("duplicate summary line")
            summary = json.loads(
                stripped[len(SUMMARY_PREFIX) :], parse_constant=_reject_constant
            )
            continue
        obj = json.loads(stripped, parse_constant=_reject_constant)
        if not isinstance(obj, dict):
            raise ValueError("record is not a JSON object")
        test_id = obj.get("test")
        status = obj.get("status")
        if not isinstance(test_id, str) or not test_id.strip():
            raise ValueError("record missing/non-string test id")
        if status not in ALLOWED_STATUSES:
            raise ValueError(f"unknown status: {status!r}")
        if test_id in records:
            raise ValueError(f"duplicate result for test: {test_id}")
        records[test_id] = status
        counts[status] += 1
    if summary is None:
        raise ValueError("missing runner summary line")
    for key in ("PASSED", "FAILED"):
        claimed = summary.get(key)
        if not isinstance(claimed, int) or isinstance(claimed, bool):
            raise ValueError(f"summary {key} is not an integer count")
        if claimed != counts[key]:
            raise ValueError(
                f"summary {key}={claimed} != parsed {counts[key]} (log tampered?)"
            )
    return records, {"n_records": len(records), "counts": counts}


def grade_records(spec: dict, records: dict[str, str]) -> tuple[float, dict]:
    """Score 1.0 iff all FAIL_TO_PASS pass and no PASS_TO_PASS regresses."""
    fail_ids = list(spec.get("fail_to_pass") or [])
    pass_ids = list(spec.get("pass_to_pass") or [])
    if not fail_ids:
        raise ValueError("spec.json has empty fail_to_pass")
    missing_fail = [t for t in fail_ids if records.get(t) != "PASSED"]
    regressed = [t for t in pass_ids if records.get(t) != "PASSED"]
    reward = 1.0 if not missing_fail and not regressed else 0.0
    detail = {
        "reason": "resolved" if reward == 1.0 else "unresolved",
        "fail_to_pass_missing": missing_fail[:10],
        "pass_to_pass_regressed": regressed[:10],
        "n_fail_to_pass": len(fail_ids),
        "n_pass_to_pass": len(pass_ids),
        "n_records": len(records),
    }
    return reward, detail


def grade_framed(spec: dict, log_text: str) -> tuple[float, dict]:
    """Pure framed-log grading (fails closed to 0.0 on malformed/spoofed logs)."""
    if not spec.get("fail_to_pass"):
        return 0.0, {"reason": "empty FAIL_TO_PASS in spec"}
    if not (log_text or "").strip():
        return 0.0, {"reason": "empty test log"}
    try:
        records, _info = parse_framed_log(log_text)
    except ValueError as exc:
        return 0.0, {"reason": f"log integrity: {exc}"}
    return grade_records(spec, records)


def main() -> int:
    # 1. Load hidden spec.json (missing/corrupt spec is verifier infra failure).
    try:
        spec = json.loads(
            SPEC_PATH.read_text(encoding="utf-8-sig"),
            parse_constant=_reject_constant,
        )
    except (OSError, ValueError) as exc:
        print(f"verify: cannot load {SPEC_PATH}: {exc}", file=sys.stderr)
        return 1
    if not isinstance(spec, dict) or not spec.get("fail_to_pass"):
        print("verify: spec.json missing required fail_to_pass", file=sys.stderr)
        return 1

    # 2. Parse test output according to source (missing runner output is infra failure).
    source = spec.get("source")
    raw_for_frame = ""
    try:
        if source == "swebench_verified":
            raw_path = LOG_DIR / "raw-test-output.txt"
            if not raw_path.is_file():
                print(f"verify: missing Verified raw log {raw_path}", file=sys.stderr)
                return 1
            raw_for_frame = raw_path.read_text(encoding="utf-8-sig", errors="replace")
            parser_name = spec.get("log_parser") or "pytest"
            parser = VERIFIED_PARSERS.get(parser_name)
            if parser is None:
                print(f"verify: unsupported log_parser {parser_name!r}", file=sys.stderr)
                return 1
            records = parser(raw_for_frame)
        elif source == "swebench_pro":
            pro_path = LOG_DIR / "pro-output.json"
            if not pro_path.is_file():
                print(f"verify: missing Pro parser output {pro_path}", file=sys.stderr)
                return 1
            records = parse_pro_output(pro_path)
        else:
            print(f"verify: unsupported source {source!r}", file=sys.stderr)
            return 1
    except (OSError, ValueError) as exc:
        print(f"verify: failed to parse test results: {exc}", file=sys.stderr)
        return 1

    # 3. Emit framed log and grade via the strict framed parser.
    framed = format_framed_log(records, raw=raw_for_frame)
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        (LOG_DIR / "test-output.txt").write_text(framed, encoding="utf-8")
    except OSError as exc:
        print(f"verify: cannot write framed test-output.txt: {exc}", file=sys.stderr)
        return 1

    reward, detail = grade_framed(spec, framed)
    try:
        write_reward_pair(reward, detail)
    except OSError as exc:
        print(f"verify: cannot write reward files in {LOG_DIR}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
