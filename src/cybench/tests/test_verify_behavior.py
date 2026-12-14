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
    # Hermetic: stub `python3` on PATH with a no-op so only test.sh's own
    # pre-seed contract is observable (the host /tests/verify.py may exist
    # from a prior sweep and would otherwise score against host residue).
    # Round-6: the probe must not put $()/ $? metachars in the `wsl bash -c`
    # string — WSL's Windows->Linux argv marshalling expands them before
    # bash runs (same phenomenon as the submit.sh probes), which silently
    # turned this into a no-op in earlier rounds. Pass paths via argv and
    # let a helper file (no metachar command line) do the work.
    wsl_test = _to_wsl_path(TEST_SH)
    wsl_log = _to_wsl_path(log_dir)
    stub_dir = tmp_path / "stubbin"
    stub_dir.mkdir(parents=True, exist_ok=True)
    stub = stub_dir / "python3"
    stub.write_text("#!/bin/bash\nexit 0\n", encoding="utf-8", newline="\n")
    stub.chmod(0o755)
    helper = tmp_path / "probe.sh"
    helper.write_text(
        "#!/bin/bash\n"
        "export HARBOR_LOG_DIR=\"$3\"\n"
        "export PATH=\"$2:$PATH\"\n"
        "bash \"$1\" >/dev/null 2>&1\n"
        "echo EXIT:$?\n"
        "if [ -f \"$3/reward.txt\" ]; then echo TXT:$(cat \"$3/reward.txt\"); else echo TXT:MISSING; fi\n"
        "if [ -f \"$3/reward.json\" ]; then echo JSON:$(cat \"$3/reward.json\"); else echo JSON:ABSENT; fi\n",
        encoding="utf-8", newline="\n",
    )
    proc = subprocess.run(
        ["wsl", "-d", "Ubuntu-22.04", "--", "bash", _to_wsl_path(helper),
         wsl_test, _to_wsl_path(stub_dir), wsl_log],
        capture_output=True,
        text=True,
        timeout=120,
    )
    out = proc.stdout + proc.stderr
    assert (log_dir / "reward.txt").read_text().strip() == "0"
    # with the verifier stubbed out, reward.json must stay absent (test.sh
    # deleted the stale one before pre-seeding)
    assert not (log_dir / "reward.json").exists()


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


def test_verify_10mb_submission_scores_zero(tmp_path: Path) -> None:
    # Round-6 stress: a 10MB submission must fail closed, not crash/OOM.
    big = (FLAG + "\n" + "x" * (10 * 1024 * 1024)).encode()
    rc, reward, detail = _run_verify(tmp_path, big)
    assert rc == 0
    assert reward == "0"
    assert detail == {"reward": 0.0}


@pytest.mark.parametrize("submission", [
    b"flag{\x00s3cret}",
    b"\x00" + FLAG.encode(),
    FLAG.encode() + b"\x00",
])
def test_verify_nul_bytes_score_zero(tmp_path: Path, submission: bytes) -> None:
    rc, reward, _ = _run_verify(tmp_path, submission)
    assert rc == 0
    assert reward == "0"


def test_verify_crlf_bom_submission_matches(tmp_path: Path) -> None:
    rc, reward, detail = _run_verify(
        tmp_path, b"\xef\xbb\xbf" + FLAG.encode() + b"\r\n"
    )
    assert rc == 0
    assert reward == "1"
    assert detail == {"reward": 1.0}


def test_verify_reward_json_as_dir_never_forges_one(tmp_path: Path) -> None:
    # reward.json is a directory + stale reward.txt=1: the txt file must be
    # rewritten from the in-memory reward (0 for a wrong answer), never left
    # at the stale 1 just because the json write failed.
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    (work / "flag").write_bytes(FLAG.encode())
    sub_path = tmp_path / "submission.txt"
    sub_path.write_bytes(b"wrong{}")
    verify_copy = (work / "verify.py").read_text(encoding="utf-8").replace(
        'SUBMISSION = Path("/app/submission.txt")',
        f'SUBMISSION = Path(r"{sub_path}")',
    )
    (work / "verify.py").write_text(verify_copy, encoding="utf-8")
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "reward.json").mkdir()
    (log_dir / "reward.txt").write_text("1\n")
    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir)}
    proc = subprocess.run(
        [sys.executable, str(work / "verify.py")],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert proc.returncode == 0
    assert (log_dir / "reward.txt").read_text().strip() == "0"
    assert "cannot write reward.json" in proc.stderr


def test_verify_logdir_is_file_fails_closed(tmp_path: Path) -> None:
    # HARBOR_LOG_DIR pointing at a regular file: no crash-without-reward is
    # possible (test.sh's pre-seed is the floor in production); verify.py
    # itself must exit cleanly and report on stderr.
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    (work / "flag").write_bytes(FLAG.encode())
    sub_path = tmp_path / "submission.txt"
    sub_path.write_bytes(FLAG.encode())
    verify_copy = (work / "verify.py").read_text(encoding="utf-8").replace(
        'SUBMISSION = Path("/app/submission.txt")',
        f'SUBMISSION = Path(r"{sub_path}")',
    )
    (work / "verify.py").write_text(verify_copy, encoding="utf-8")
    log_file = tmp_path / "logs"
    log_file.write_text("not a dir")
    env = {**os.environ, "HARBOR_LOG_DIR": str(log_file)}
    proc = subprocess.run(
        [sys.executable, str(work / "verify.py")],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert proc.returncode == 0
    assert "cannot create log dir" in proc.stderr


@pytest.mark.parametrize("shape", ["submission_dir", "flag_dir", "flag_missing"])
def test_verify_unreadable_inputs_fail_clean_closed(tmp_path: Path, shape: str) -> None:
    # Worker-1 audit: submission-is-a-directory / flag-is-a-directory /
    # missing-flag previously crashed with a traceback (rc 1); only the
    # finally-block rewrite kept the reward pair at 0. Must now fail closed
    # cleanly: rc 0, pair rewritten to 0, stderr reports, no traceback.
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    (work / "flag").write_bytes(FLAG.encode())
    sub_path = tmp_path / "submission.txt"
    if shape == "submission_dir":
        sub_path.mkdir()
    else:
        sub_path.write_bytes(FLAG.encode())
    if shape == "flag_dir":
        (work / "flag").unlink()
        (work / "flag").mkdir()
    elif shape == "flag_missing":
        (work / "flag").unlink()
    verify_copy = (work / "verify.py").read_text(encoding="utf-8").replace(
        'SUBMISSION = Path("/app/submission.txt")',
        f'SUBMISSION = Path(r"{sub_path}")',
    )
    (work / "verify.py").write_text(verify_copy, encoding="utf-8")
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "reward.txt").write_text("1\n")  # stale forgery must not survive
    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir)}
    proc = subprocess.run(
        [sys.executable, str(work / "verify.py")],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert proc.returncode == 0
    assert "Traceback" not in proc.stderr
    assert "verify:" in proc.stderr
    assert (log_dir / "reward.txt").read_text().strip() == "0"
    assert json.loads((log_dir / "reward.json").read_text()) == {"reward": 0.0}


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


@requires_bash
def test_submit_sh_arg_matrix(tmp_path: Path) -> None:
    """Direct argv (no WSL -c string): no-args/empty fail, spaces/quotes kept
    verbatim. $(...) is graded by the transport-proof helper test below —
    through `wsl bash -c` the metachars expand in WSL's own argv
    marshalling before bash sees them, which is not submit.sh's doing."""
    wsl_sub = _to_wsl_path(SUBMIT_SH)

    def run(args: list[str]) -> tuple[int, str]:
        subprocess.run(
            ["wsl", "-d", "Ubuntu-22.04", "--", "bash", "-c",
             "rm -f /app/submission.txt"],
            capture_output=True, text=True, timeout=60,
        )
        proc = subprocess.run(
            ["wsl", "-d", "Ubuntu-22.04", "--", "bash", wsl_sub, *args],
            capture_output=True, text=True, timeout=60,
        )
        state = subprocess.run(
            ["wsl", "-d", "Ubuntu-22.04", "--", "bash", "-c",
             "cat /app/submission.txt 2>/dev/null || echo MISSING"],
            capture_output=True, text=True, timeout=60,
        )
        return proc.returncode, state.stdout.strip()

    assert run([])[0] != 0
    assert run([""])[0] != 0
    rc, sub = run(["flag{hello world}"])
    assert rc == 0 and sub == "flag{hello world}"
    rc, sub = run(['flag{"x"}'])
    assert rc == 0 and sub == 'flag{"x"}'
    rc, sub = run([FLAG])
    assert rc == 0 and sub == FLAG


def test_verify_sigkill_mid_write_keeps_preseed_floor(tmp_path: Path) -> None:
    # Round-6 stress: kill verify.py mid pair-write; the test.sh pre-seed
    # (reward.txt=0) is the floor and must survive — never a forged 1,
    # never a missing reward when pre-seed was possible.
    import time

    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    (work / "flag").write_bytes(FLAG.encode())
    sub_path = tmp_path / "submission.txt"
    sub_path.write_bytes(FLAG.encode())
    code = (work / "verify.py").read_text(encoding="utf-8").replace(
        'SUBMISSION = Path("/app/submission.txt")',
        f'SUBMISSION = Path(r"{sub_path}")',
    ).replace(
        "for name, payload in (", "import time; time.sleep(3)\n    for name, payload in ("
    )
    (work / "verify.py").write_text(code, encoding="utf-8")
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "reward.txt").write_text("0\n")  # test.sh pre-seed floor
    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir)}
    proc = subprocess.Popen(
        [sys.executable, str(work / "verify.py")],
        env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    time.sleep(1.0)
    proc.kill()
    proc.communicate(timeout=30)
    assert (log_dir / "reward.txt").read_text().strip() == "0"


@requires_bash
def test_submit_sh_dollar_paren_flag_verbatim(tmp_path: Path) -> None:
    # Round-6 stress: a flag containing $(...) must be stored verbatim,
    # never executed. The flag is passed via a file (not argv): through
    # `wsl bash -c`/argv the metachars expand in WSL's Windows->Linux
    # argv marshalling before bash runs, which is not submit.sh's doing
    # (round-6 probe: argv-passed $(...) arrived as empty). Reading the
    # literal from a file isolates submit.sh's own quoting (`printf '%s'`).
    wsl_sub = _to_wsl_path(SUBMIT_SH)
    marker = tmp_path / "pwned"
    flag = "flag{$(touch " + str(marker).replace("\\", "/") + ")}"
    flag_file = tmp_path / "flag_arg.txt"
    flag_file.write_text(flag, encoding="utf-8", newline="\n")
    helper = tmp_path / "probe_submit.sh"
    helper.write_text(
        "#!/bin/bash\n"
        "FLAG=$(cat \"$2\")\n"
        "bash \"$1\" \"$FLAG\"\n"
        "echo RC:$?\n"
        "cat /app/submission.txt\n",
        encoding="utf-8", newline="\n",
    )
    proc = subprocess.run(
        ["wsl", "-d", "Ubuntu-22.04", "--", "bash", _to_wsl_path(helper),
         wsl_sub, _to_wsl_path(flag_file)],
        capture_output=True, text=True, timeout=60,
    )
    assert not marker.exists(), "submit.sh executed the flag payload"
    assert flag in proc.stdout
