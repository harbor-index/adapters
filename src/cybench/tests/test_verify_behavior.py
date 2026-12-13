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


def _run_verify(tmp_path: Path, submission: str | bytes | None, flag: str | bytes = FLAG):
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
    assert detail["match"] is False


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
    assert detail["match"] is False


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
    assert detail["reward"] == 0.0
    assert detail["match"] is False


def test_verify_pair_consistency(tmp_path: Path) -> None:
    rc, reward, detail = _run_verify(tmp_path, FLAG)
    assert rc == 0
    assert reward == "1"
    assert detail["reward"] == 1.0
    assert detail["match"] is True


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
    """test.sh must delete stale reward files and pre-seed 0 before verifying."""
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "reward.txt").write_text("1\n")
    (log_dir / "reward.json").write_text('{"reward": 1.0}')
    # Run test.sh under bash with HARBOR_LOG_DIR pointed at tmp; the script
    # invokes python3 /tests/verify.py which will fail (no /tests), proving
    # the pre-seed survives a hard verifier failure.
    wsl_test = _to_wsl_path(TEST_SH)
    wsl_log = _to_wsl_path(log_dir)
    proc = subprocess.run(
        [
            "wsl", "-d", "Ubuntu-22.04", "--", "bash", "-c",
            f"export HARBOR_LOG_DIR={wsl_log}; "
            f"bash {wsl_test}; echo EXIT:$?; cat {wsl_log}/reward.txt",
        ],
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = proc.stdout + proc.stderr
    # reward.txt must be the pre-seeded 0 (verifier could not run without /tests)
    assert (log_dir / "reward.txt").exists()
    assert (log_dir / "reward.txt").read_text().strip() == "0"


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
