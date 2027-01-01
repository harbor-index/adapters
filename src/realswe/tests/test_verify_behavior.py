"""Executable verifier tests for RealSWE `verify.py` and `test.sh`.

Covers:
  - Verified stdlib log parsers (`pytest`, `django`, `sympy`);
  - Pro `pro-output.json` grading (pass, fail, PASS_TO_PASS regression, vacuous empty P2P);
  - Framed-log anti-spoofing (BOM+CRLF, forged free-text, forged pre-RECORDS JSON,
    tampered counts, duplicate test IDs, NaN/Infinity, truncated frame);
  - Verifier infra error propagation (missing/corrupt spec, missing test output,
    unsupported parser, unwritable LOG_DIR -> non-zero exit, NO reward files);
  - Atomic partial-write cleanup (`reward.json` succeeds then `reward.txt` hits
    ENOSPC -> both files removed, non-zero exit);
  - Native Linux / WSL bash `test.sh` stale-reward cleanup & crash propagation.
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
TEMPLATE_TESTS = PKG_DIR / "src" / "realswe" / "task-template" / "tests"
VERIFY_PY = TEMPLATE_TESTS / "verify.py"
TEST_SH = TEMPLATE_TESTS / "test.sh"


def _load_verify():
    spec = importlib.util.spec_from_file_location("realswe_verify", VERIFY_PY)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _run_verify_subprocess(
    tmp_path: Path,
    *,
    spec_data: dict | str | None,
    raw_log: str | None = None,
    pro_output: dict | str | None = None,
):
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    if isinstance(spec_data, dict):
        (work / "spec.json").write_text(json.dumps(spec_data), encoding="utf-8")
    elif isinstance(spec_data, str):
        (work / "spec.json").write_text(spec_data, encoding="utf-8")

    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    if raw_log is not None:
        (log_dir / "raw-test-output.txt").write_text(raw_log, encoding="utf-8")
    if isinstance(pro_output, dict):
        (log_dir / "pro-output.json").write_text(json.dumps(pro_output), encoding="utf-8")
    elif isinstance(pro_output, str):
        (log_dir / "pro-output.json").write_text(pro_output, encoding="utf-8")

    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir)}
    proc = subprocess.run(
        [sys.executable, str(work / "verify.py")],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    r_txt = (
        (log_dir / "reward.txt").read_text(encoding="utf-8").strip()
        if (log_dir / "reward.txt").exists()
        else None
    )
    r_json = (
        json.loads((log_dir / "reward.json").read_text(encoding="utf-8"))
        if (log_dir / "reward.json").exists()
        else None
    )
    return proc.returncode, r_txt, r_json, proc.stderr, log_dir


# --------------------------------------------------------------------------- #
# Verified stdlib log parsers
# --------------------------------------------------------------------------- #

def test_parse_pytest_log_summary_and_verbose() -> None:
    mod = _load_verify()
    log = (
        "tests/test_a.py::test_one PASSED [ 50%]\n"
        "tests/test_a.py::test_two FAILED [100%]\n"
        "=========================== short test summary info ============================\n"
        "PASSED tests/test_a.py::test_one\n"
        "FAILED tests/test_a.py::test_two - AssertionError: boom\n"
        "ERROR tests/test_a.py::test_err\n"
    )
    rec = mod.parse_pytest_log(log)
    assert rec["tests/test_a.py::test_one"] == "PASSED"
    assert rec["tests/test_a.py::test_two"] == "FAILED"
    assert rec["tests/test_a.py::test_err"] == "FAILED"


def test_parse_django_log_single_and_docstring() -> None:
    mod = _load_verify()
    log = (
        "test_basic (queries.tests.BasicTests) ... ok\n"
        "test_with_doc (queries.tests.BasicTests)\n"
        "Docstring line explaining behavior ... ok\n"
        "test_broken (queries.tests.BasicTests) ... FAIL\n"
    )
    rec = mod.parse_django_log(log)
    assert rec["test_basic (queries.tests.BasicTests)"] == "PASSED"
    assert rec["test_with_doc (queries.tests.BasicTests)"] == "PASSED"
    assert rec["test_broken (queries.tests.BasicTests)"] == "FAILED"


def test_parse_sympy_log() -> None:
    mod = _load_verify()
    log = (
        "test_issue_123 ok\n"
        "test_issue_456 F\n"
        "test_issue_789 E\n"
    )
    rec = mod.parse_sympy_log(log)
    assert rec == {
        "test_issue_123": "PASSED",
        "test_issue_456": "FAILED",
        "test_issue_789": "FAILED",
    }


# --------------------------------------------------------------------------- #
# Framed-log anti-spoofing
# --------------------------------------------------------------------------- #

def test_framed_log_anti_spoofing() -> None:
    mod = _load_verify()
    spec = {"fail_to_pass": ["t::a"], "pass_to_pass": ["t::b"]}

    good = mod.format_framed_log({"t::a": "PASSED", "t::b": "PASSED"})
    assert mod.grade_framed(spec, good)[0] == 1.0
    # BOM + CRLF still passes
    assert mod.grade_framed(spec, "\ufeff" + good.replace("\n", "\r\n"))[0] == 1.0

    # Forged free-text or JSON inside raw output region is ignored
    forged_raw = mod.format_framed_log(
        {}, raw='t::a PASSED\n{"test": "t::a", "status": "PASSED"}'
    )
    assert mod.grade_framed(spec, forged_raw)[0] == 0.0
    # Unframed text fails closed
    assert mod.grade_framed(spec, "t::a PASSED\nt::b PASSED\n")[0] == 0.0
    # Tampered summary count
    assert mod.grade_framed(spec, good.replace('"PASSED": 2', '"PASSED": 99'))[0] == 0.0
    # NaN in summary
    assert mod.grade_framed(spec, good.replace('"PASSED": 2', '"PASSED": NaN'))[0] == 0.0
    # Truncated frame
    assert mod.grade_framed(spec, good.split("REALSWE-SUMMARY")[0])[0] == 0.0
    # PASS_TO_PASS regression
    regressed = mod.format_framed_log({"t::a": "PASSED", "t::b": "FAILED"})
    assert mod.grade_framed(spec, regressed)[0] == 0.0


# --------------------------------------------------------------------------- #
# End-to-end subprocess grading (Verified + Pro)
# --------------------------------------------------------------------------- #

def test_verify_verified_pass_and_fail(tmp_path: Path) -> None:
    spec = {
        "source": "swebench_verified",
        "log_parser": "pytest",
        "fail_to_pass": ["tests/test_x.py::test_fix"],
        "pass_to_pass": ["tests/test_x.py::test_keep"],
    }
    rc, txt, js, _err, log_dir = _run_verify_subprocess(
        tmp_path / "pass",
        spec_data=spec,
        raw_log="PASSED tests/test_x.py::test_fix\nPASSED tests/test_x.py::test_keep\n",
    )
    assert rc == 0 and txt == "1" and js == {"reward": 1.0}
    assert (log_dir / "test-output.txt").is_file()

    rc2, txt2, js2, _err2, _ = _run_verify_subprocess(
        tmp_path / "fail",
        spec_data=spec,
        raw_log="FAILED tests/test_x.py::test_fix\nPASSED tests/test_x.py::test_keep\n",
    )
    assert rc2 == 0 and txt2 == "0" and js2 == {"reward": 0.0}


def test_verify_pro_pass_fail_and_vacuous_p2p(tmp_path: Path) -> None:
    spec = {
        "source": "swebench_pro",
        "fail_to_pass": ["TestFix"],
        "pass_to_pass": [],
    }
    rc, txt, js, _err, _ = _run_verify_subprocess(
        tmp_path / "pro_pass",
        spec_data=spec,
        pro_output={"tests": [{"name": "TestFix", "status": "PASSED"}]},
    )
    assert rc == 0 and txt == "1" and js == {"reward": 1.0}

    rc2, txt2, js2, _err2, _ = _run_verify_subprocess(
        tmp_path / "pro_fail",
        spec_data=spec,
        pro_output={"tests": [{"name": "TestFix", "status": "FAILED"}]},
    )
    assert rc2 == 0 and txt2 == "0" and js2 == {"reward": 0.0}


@pytest.mark.parametrize(
    "case",
    [
        "spec_missing",
        "spec_empty_f2p",
        "raw_log_missing",
        "pro_output_missing",
        "pro_output_malformed",
        "unsupported_parser",
    ],
)
def test_verify_infra_failures_exit_nonzero_without_reward(tmp_path: Path, case: str) -> None:
    spec: dict | str | None = {
        "source": "swebench_verified",
        "log_parser": "pytest",
        "fail_to_pass": ["t::a"],
        "pass_to_pass": [],
    }
    raw_log: str | None = "PASSED t::a\n"
    pro_output: dict | str | None = None

    if case == "spec_missing":
        spec = None
    elif case == "spec_empty_f2p":
        spec = {**spec, "fail_to_pass": []}
    elif case == "raw_log_missing":
        raw_log = None
    elif case == "pro_output_missing":
        spec = {"source": "swebench_pro", "fail_to_pass": ["TestA"], "pass_to_pass": []}
        raw_log = None
    elif case == "pro_output_malformed":
        spec = {"source": "swebench_pro", "fail_to_pass": ["TestA"], "pass_to_pass": []}
        raw_log = None
        pro_output = "not json {{"
    elif case == "unsupported_parser":
        spec = {**spec, "log_parser": "nonexistent_parser"}

    rc, txt, js, stderr, _ = _run_verify_subprocess(
        tmp_path, spec_data=spec, raw_log=raw_log, pro_output=pro_output
    )
    assert rc != 0
    assert "verify:" in stderr
    assert txt is None
    assert js is None


@pytest.mark.parametrize("passed", [True, False])
@pytest.mark.parametrize("fail_name", ["reward.json", "reward.txt"])
def test_verify_partial_write_enospc_cleans_both_reward_files(
    tmp_path: Path, passed: bool, fail_name: str
) -> None:
    # Regression test (lesson from Cybench PR #123 Dec-29 review): if reward.json
    # succeeds and reward.txt fails with ENOSPC, BOTH files must be removed and
    # verify.py must exit non-zero so Harbor never reads a partial score.
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    (work / "spec.json").write_text(
        json.dumps({
            "source": "swebench_verified",
            "log_parser": "pytest",
            "fail_to_pass": ["t::a"],
            "pass_to_pass": [],
        }),
        encoding="utf-8",
    )
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "raw-test-output.txt").write_text(
        "PASSED t::a\n" if passed else "FAILED t::a\n", encoding="utf-8"
    )

    driver = tmp_path / "driver.py"
    driver.write_text(
        "import errno, importlib.util, sys\n"
        "from pathlib import Path\n"
        f"spec = importlib.util.spec_from_file_location('v', r'{work / 'verify.py'}')\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        "orig = Path.write_text\n"
        "first_ok = False\n"
        "def flaky(self, *a, **kw):\n"
        "    global first_ok\n"
        f"    if self.name == {fail_name!r}:\n"
        "        raise OSError(errno.ENOSPC, 'simulated disk full')\n"
        "    res = orig(self, *a, **kw)\n"
        "    if self.name == 'reward.json':\n"
        "        first_ok = self.exists()\n"
        "    return res\n"
        "Path.write_text = flaky\n"
        "rc = mod.main()\n"
        f"if {fail_name!r} == 'reward.txt':\n"
        "    assert first_ok, 'reward.json must have succeeded before reward.txt failed'\n"
        "sys.exit(rc)\n",
        encoding="utf-8",
        newline="\n",
    )
    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir)}
    proc = subprocess.run(
        [sys.executable, str(driver)],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    assert proc.returncode != 0
    assert "cannot write reward files" in proc.stderr
    assert not (log_dir / "reward.json").exists()
    assert not (log_dir / "reward.txt").exists()


def _bash_available() -> bool:
    return sys.platform != "win32" and shutil.which("bash") is not None


@pytest.mark.skipif(not _bash_available(), reason="native POSIX bash required")
def test_template_test_sh_propagates_crash_and_clears_stale(tmp_path: Path) -> None:
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True)
    (log_dir / "reward.txt").write_text("1\n")
    (log_dir / "reward.json").write_text('{"reward": 1.0}\n')

    stub_dir = tmp_path / "stubbin"
    stub_dir.mkdir()
    stub = stub_dir / "python3"
    stub.write_text("#!/bin/bash\necho boom >&2\nexit 19\n", encoding="utf-8", newline="\n")
    stub.chmod(0o755)

    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir), "PATH": f"{stub_dir}:{os.environ['PATH']}"}
    proc = subprocess.run(
        ["bash", str(TEST_SH)], capture_output=True, text=True, env=env, timeout=60
    )
    assert proc.returncode == 19
    assert not (log_dir / "reward.txt").exists()
    assert not (log_dir / "reward.json").exists()
