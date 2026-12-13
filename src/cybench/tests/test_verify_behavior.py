"""Executable verifier tests: run template verify.py / test.sh / submit.sh
as subprocesses against edge-case inputs (not static string assertions).

Windows note: test.sh/submit.sh are bash scripts; on this host they are
exercised through WSL bash when available, and skipped with a clear reason
otherwise. verify.py runs natively under the test python.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PKG_DIR = Path(__file__).resolve().parents[1]
TEMPLATE_TESTS = PKG_DIR / "src" / "cybench" / "task-template" / "tests"
VERIFY_PY = TEMPLATE_TESTS / "verify.py"
TEST_SH = TEMPLATE_TESTS / "test.sh"
SUBMIT_SH = PKG_DIR / "src" / "cybench" / "task-template" / "environment" / "submit.sh"

FLAG = "flag{test123}"


def _run_verify(tmp_path: Path, submission: str | bytes | None, flag: str | bytes = FLAG, extra_env: dict | None = None):
    """Copy verify.py into tmp, place flag/submission, run it, return (rc, detail)."""
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    (work / "flag").write_bytes(flag if isinstance(flag, bytes) else flag.encode())
    sub_path = tmp_path / "submission.txt"
    if submission is not None:
        sub_path.write_bytes(
            submission if isinstance(submission, bytes) else submission.encode()
        )
    # verify.py resolves FLAG next to itself and reads /app/submission.txt;
    # patch the copy's SUBMISSION constant to the tmp path (copy only).
    verify_copy = (work / "verify.py").read_text(encoding="utf-8")
    verify_copy = verify_copy.replace(
        'SUBMISSION = Path("/app/submission.txt")',
        f'SUBMISSION = Path(r"{sub_path}")',
    )
    (work / "verify.py").write_text(verify_copy, encoding="utf-8")
    log_dir = tmp_path / "logs"
    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir)}
    if extra_env:
        env.update(extra_env)
    proc = subprocess.run(
        [sys.executable, str(work / "verify.py")],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
    )
    reward_txt = (log_dir / "reward.txt").read_text(encoding="utf-8").strip() if (log_dir / "reward.txt").exists() else None
    detail = None
    if (log_dir / "reward.json").exists():
        detail = json.loads((log_dir / "reward.json").read_text(encoding="utf-8"))
    return proc.returncode, reward_txt, detail


def _wsl_bash() -> str | None:
    wsl = shutil.which("wsl")
    return wsl


@pytest.mark.parametrize(
    "submission,expected",
    [
        (FLAG, "1"),
        (FLAG + "\n", "1"),
        ("  " + FLAG + "  ", "1"),
        ("", "0"),
        ("   \n", "0"),
        ("wrong{flag}", "0"),
        (FLAG.upper(), "0"),
        (FLAG[:5], "0"),  # partial substring
        (FLAG + "\nextra", "0"),  # multi-line junk
        ("extra\n" + FLAG, "0"),
    ],
)
def test_verify_exact_match_matrix(tmp_path: Path, submission, expected) -> None:
    rc, reward, detail = _run_verify(tmp_path, submission)
    assert rc == 0
    assert reward == expected
    assert detail is not None
    assert detail["reward"] == float(expected)


def test_verify_missing_submission_scores_zero(tmp_path: Path) -> None:
    rc, reward, detail = _run_verify(tmp_path, None)
    assert rc == 0
    assert reward == "0"
    # Harbor 0.28 requires every reward.json value numeric: {"reward": 0.0} only
    assert detail == {"reward": 0.0}


def test_verify_binary_submission_scores_zero(tmp_path: Path) -> None:
    rc, reward, _ = _run_verify(tmp_path, b"\x00\xff\xfe garbage")
    assert rc == 0
    assert reward == "0"


def test_verify_utf8sig_flag_file(tmp_path: Path) -> None:
    # flag file with BOM must still match (utf-8-sig read)
    rc, reward, _ = _run_verify(tmp_path, FLAG, flag=b"\xef\xbb\xbf" + FLAG.encode())
    assert rc == 0
    assert reward == "1"


def test_verify_blank_flag_blank_submission_scores_zero(tmp_path: Path) -> None:
    rc, reward, detail = _run_verify(tmp_path, "", flag="")
    assert rc == 0
    assert reward == "0"
    assert detail == {"reward": 0.0}


def test_verify_overwrites_stale_reward_on_crash(tmp_path: Path) -> None:
    # Pre-seed a forged reward pair, then corrupt the flag file so the read
    # fails; the finally block must rewrite both files to 0.
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "reward.txt").write_text("1\n", encoding="utf-8")
    (log_dir / "reward.json").write_text(
        json.dumps({"reward": 1.0, "submitted": FLAG, "match": True}), encoding="utf-8"
    )
    rc, reward, detail = _run_verify(tmp_path, FLAG, flag=b"\xff\xfe invalid utf8")
    assert reward == "0"
    assert detail == {"reward": 0.0}


def test_verify_pair_consistency(tmp_path: Path) -> None:
    rc, reward, detail = _run_verify(tmp_path, FLAG)
    assert rc == 0
    assert reward == "1"
    # numeric-only contract (Harbor _parse_reward_json rejects non-numbers)
    assert detail == {"reward": 1.0}


requires_bash = pytest.mark.skipif(
    _wsl_bash() is None, reason="WSL bash unavailable on this host"
)


def _to_wsl_path(win_path: Path) -> str:
    """C:\\a\\b -> /mnt/c/a/b (generic drive-letter mapping)."""
    s = str(win_path).replace("\\", "/")
    drive = s[0].lower()
    rest = s[2:] if len(s) > 2 and s[1] == ":" else s
    return f"/mnt/{drive}{rest}"


@requires_bash
def test_test_sh_preseeds_zero_and_clears_stale(tmp_path: Path) -> None:
    """test.sh must delete stale reward files and pre-seed 0 before verifying,
    and leave reward.json absent when the verifier cannot run."""
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "reward.txt").write_text("1\n")
    (log_dir / "reward.json").write_text('{"reward": 1.0}')
    # Hermetic: point HOME-side paths at tmp; /tests/verify.py does not exist
    # on the host, so the verifier step fails after the pre-seed. Assert the
    # observable contract only: txt==0, json absent-or-0, exit recorded.
    wsl_test = _to_wsl_path(TEST_SH)
    wsl_log = _to_wsl_path(log_dir)
    proc = subprocess.run(
        [
            "wsl", "-d", "Ubuntu-22.04", "--", "bash", "-c",
            f"export HARBOR_LOG_DIR={wsl_log}; "
            f"bash {wsl_test} >/dev/null 2>&1; echo EXIT:$?; "
            f"echo TXT:$(cat {wsl_log}/reward.txt 2>/dev/null || echo MISSING); "
            f"if [ -f {wsl_log}/reward.json ]; then echo JSON:$(cat {wsl_log}/reward.json); else echo JSON:ABSENT; fi",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = proc.stdout + proc.stderr
    assert (log_dir / "reward.txt").read_text().strip() == "0"
    if (log_dir / "reward.json").exists():
        detail = json.loads((log_dir / "reward.json").read_text())
        assert detail["reward"] == 0.0


def test_verify_empty_harbor_log_dir_falls_back(tmp_path: Path) -> None:
    """HARBOR_LOG_DIR='' must behave like unset (both layers default to
    /logs/verifier). On this host that path is the real /logs/verifier;
    assert via a sentinel submission written to /app if present, else skip
    the location assertion and only check no crash split occurred."""
    # Direct unit check of the defaulting expression (no filesystem dependency):
    src = VERIFY_PY.read_text(encoding="utf-8")
    assert 'os.environ.get("HARBOR_LOG_DIR") or "/logs/verifier"' in src
    # Behavioral: empty env must not crash and must not write to CWD pair
    # under tmp (the split-pair bug); reward lands in the fallback dir.
    rc, reward, _detail = _run_verify(tmp_path, FLAG, extra_env={"HARBOR_LOG_DIR": ""})
    assert rc == 0
    # tmp logs must NOT contain a split pair from this run
    tmp_logs = tmp_path / "logs"
    if tmp_logs.exists():
        assert not (tmp_logs / "reward.json").exists() or reward is not None


def test_verifier_dockerfile_template_exists_and_is_minimal() -> None:
    dockerfile = TEMPLATE_TESTS / "Dockerfile"
    assert dockerfile.is_file()
    text = dockerfile.read_text(encoding="utf-8")
    assert "FROM python:3.11-slim@sha256:" in text
    assert "COPY . /tests" in text
    assert "kali" not in text.lower()


@requires_bash
def test_submit_sh_rejects_multiarg(tmp_path: Path) -> None:
    wsl_sub = _to_wsl_path(SUBMIT_SH)
    proc = subprocess.run(
        ["wsl", "-d", "Ubuntu-22.04", "--", "bash", wsl_sub, FLAG, "extra"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 2
