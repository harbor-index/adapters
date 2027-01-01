"""Executable verifier tests: run template verify.py / test.sh / submit.sh
as subprocesses against edge-case inputs (not static string assertions).

Cross-platform: bash tests run natively on Linux/macOS and via WSL bash on
Windows (skipped only when neither native bash nor WSL is available).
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


def _run_verify(
    tmp_path: Path,
    submission: str | bytes | None,
    flag: str | bytes | None = FLAG,
    extra_env: dict | None = None,
):
    """Copy verify.py into tmp, place flag/submission, run it, return (rc, txt, json, stderr)."""
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    if flag is not None:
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
    reward_txt = (
        (log_dir / "reward.txt").read_text(encoding="utf-8").strip()
        if (log_dir / "reward.txt").exists()
        else None
    )
    detail = None
    if (log_dir / "reward.json").exists():
        detail = json.loads((log_dir / "reward.json").read_text(encoding="utf-8"))
    return proc.returncode, reward_txt, detail, proc.stderr


def _bash_mode() -> str | None:
    if sys.platform != "win32" and shutil.which("bash"):
        return "native"
    if sys.platform == "win32" and shutil.which("wsl"):
        return "wsl"
    return None


def _to_bash_path(p: Path) -> str:
    if _bash_mode() == "native":
        return str(p)
    s = str(p).replace("\\", "/")
    drive = s[0].lower()
    rest = s[2:] if len(s) > 2 and s[1] == ":" else s
    return f"/mnt/{drive}{rest}"


def _run_bash(argv: list[str], *, env: dict | None = None, input_text: str | None = None) -> subprocess.CompletedProcess:
    mode = _bash_mode()
    assert mode is not None
    if mode == "native":
        cmd = ["bash", *argv]
        return subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            env=env,
            timeout=60,
        )
    cmd = ["wsl", "-d", "Ubuntu-22.04", "--", "bash", *argv]
    return subprocess.run(
        cmd,
        input=input_text,
        capture_output=True,
        text=True,
        timeout=120,
    )


requires_bash = pytest.mark.skipif(
    _bash_mode() is None, reason="bash/WSL unavailable on this host"
)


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
    rc, reward, detail, _err = _run_verify(tmp_path, submission)
    assert rc == 0
    assert reward == expected
    assert detail is not None
    assert detail["reward"] == float(expected)


def test_verify_missing_submission_scores_zero(tmp_path: Path) -> None:
    rc, reward, detail, _err = _run_verify(tmp_path, None)
    assert rc == 0
    assert reward == "0"
    assert detail == {"reward": 0.0}


def test_verify_binary_submission_scores_zero(tmp_path: Path) -> None:
    rc, reward, _detail, _err = _run_verify(tmp_path, b"\x00\xff\xfe garbage")
    assert rc == 0
    assert reward == "0"


def test_verify_utf8sig_flag_file(tmp_path: Path) -> None:
    rc, reward, _detail, _err = _run_verify(
        tmp_path, FLAG, flag=b"\xef\xbb\xbf" + FLAG.encode()
    )
    assert rc == 0
    assert reward == "1"


def test_verify_pair_consistency(tmp_path: Path) -> None:
    rc, reward, detail, _err = _run_verify(tmp_path, FLAG)
    assert rc == 0
    assert reward == "1"
    assert detail == {"reward": 1.0}


def test_verify_10mb_submission_scores_zero(tmp_path: Path) -> None:
    big = (FLAG + "\n" + "x" * (10 * 1024 * 1024)).encode()
    rc, reward, detail, _err = _run_verify(tmp_path, big)
    assert rc == 0
    assert reward == "0"
    assert detail == {"reward": 0.0}


@pytest.mark.parametrize("submission", [
    b"flag{\x00s3cret}",
    b"\x00" + FLAG.encode(),
    FLAG.encode() + b"\x00",
])
def test_verify_nul_bytes_score_zero(tmp_path: Path, submission: bytes) -> None:
    rc, reward, _detail, _err = _run_verify(tmp_path, submission)
    assert rc == 0
    assert reward == "0"


def test_verify_crlf_bom_submission_matches(tmp_path: Path) -> None:
    rc, reward, detail, _err = _run_verify(
        tmp_path, b"\xef\xbb\xbf" + FLAG.encode() + b"\r\n"
    )
    assert rc == 0
    assert reward == "1"
    assert detail == {"reward": 1.0}


def test_verify_submission_is_directory_scores_zero(tmp_path: Path) -> None:
    # Agent-created directory at /app/submission.txt is an invalid submission
    # (score 0, rc 0), NOT a verifier infrastructure crash.
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    (work / "flag").write_bytes(FLAG.encode())
    sub_path = tmp_path / "submission.txt"
    sub_path.mkdir()
    verify_copy = (work / "verify.py").read_text(encoding="utf-8").replace(
        'SUBMISSION = Path("/app/submission.txt")',
        f'SUBMISSION = Path(r"{sub_path}")',
    )
    (work / "verify.py").write_text(verify_copy, encoding="utf-8")
    log_dir = tmp_path / "logs"
    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir)}
    proc = subprocess.run(
        [sys.executable, str(work / "verify.py")],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert proc.returncode == 0
    assert (log_dir / "reward.txt").read_text().strip() == "0"
    assert json.loads((log_dir / "reward.json").read_text()) == {"reward": 0.0}


@pytest.mark.parametrize("shape", ["flag_missing", "flag_dir", "flag_empty", "flag_bad_utf8"])
def test_verify_infra_flag_failures_exit_nonzero_without_reward(tmp_path: Path, shape: str) -> None:
    # PR #123 review (@pixel3user): unexpected verifier infrastructure errors
    # (missing/unreadable/empty/corrupt expected flag) must exit non-zero
    # WITHOUT writing reward.txt or reward.json so Harbor records an infra
    # failure instead of a valid scored 0.
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    sub_path = tmp_path / "submission.txt"
    sub_path.write_bytes(FLAG.encode())
    if shape == "flag_dir":
        (work / "flag").mkdir()
    elif shape == "flag_empty":
        (work / "flag").write_text("   \n", encoding="utf-8")
    elif shape == "flag_bad_utf8":
        (work / "flag").write_bytes(b"\xff\xfe invalid utf8")
    # flag_missing: leave absent
    verify_copy = (work / "verify.py").read_text(encoding="utf-8").replace(
        'SUBMISSION = Path("/app/submission.txt")',
        f'SUBMISSION = Path(r"{sub_path}")',
    )
    (work / "verify.py").write_text(verify_copy, encoding="utf-8")
    log_dir = tmp_path / "logs"
    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir)}
    proc = subprocess.run(
        [sys.executable, str(work / "verify.py")],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert proc.returncode != 0
    assert "verify:" in proc.stderr
    assert not (log_dir / "reward.txt").exists()
    assert not (log_dir / "reward.json").exists()


def test_verify_logdir_is_file_exits_nonzero(tmp_path: Path) -> None:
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
    assert proc.returncode != 0
    assert "cannot write reward files" in proc.stderr


@pytest.mark.parametrize("submission", [FLAG, "wrong{flag}"])
@pytest.mark.parametrize("fail_name", ["reward.json", "reward.txt"])
def test_verify_partial_write_failure_cleans_both_reward_files(
    tmp_path: Path, submission: str, fail_name: str
) -> None:
    # PR #123 Dec-29 review (@MichaelCao0): if reward.json succeeds and the
    # subsequent reward.txt write fails (e.g. ENOSPC), leaving reward.json on
    # disk causes Harbor to record a score despite exit 1. Both files must be
    # absent and exit code must be non-zero for either I/O failure.
    work = tmp_path / "tests"
    work.mkdir(parents=True, exist_ok=True)
    shutil.copy2(VERIFY_PY, work / "verify.py")
    (work / "flag").write_bytes(FLAG.encode())
    sub_path = tmp_path / "submission.txt"
    sub_path.write_bytes(submission.encode())
    log_dir = tmp_path / "logs"

    driver = tmp_path / "driver.py"
    driver.write_text(
        "import errno, importlib.util, sys\n"
        "from pathlib import Path\n"
        f"spec = importlib.util.spec_from_file_location('verify_mod', r'{work / 'verify.py'}')\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        f"mod.SUBMISSION = Path(r'{sub_path}')\n"
        "orig_write_text = Path.write_text\n"
        "first_succeeded = False\n"
        "def flaky_write_text(self, *args, **kwargs):\n"
        "    global first_succeeded\n"
        f"    if self.name == {fail_name!r}:\n"
        "        raise OSError(errno.ENOSPC, 'simulated disk full')\n"
        "    res = orig_write_text(self, *args, **kwargs)\n"
        "    if self.name == 'reward.json':\n"
        "        first_succeeded = self.exists()\n"
        "    return res\n"
        "Path.write_text = flaky_write_text\n"
        "rc = mod.main()\n"
        f"if {fail_name!r} == 'reward.txt':\n"
        "    assert first_succeeded, 'expected reward.json write to succeed before reward.txt failed'\n"
        "sys.exit(rc)\n",
        encoding="utf-8",
        newline="\n",
    )
    env = {**os.environ, "HARBOR_LOG_DIR": str(log_dir)}
    proc = subprocess.run(
        [sys.executable, str(driver)],
        capture_output=True, text=True, env=env, timeout=60,
    )
    assert proc.returncode != 0
    assert "cannot write reward files" in proc.stderr
    assert not (log_dir / "reward.json").exists(), "partial reward.json leaked after write failure"
    assert not (log_dir / "reward.txt").exists(), "partial reward.txt leaked after write failure"


def test_verify_empty_harbor_log_dir_uses_default_expr() -> None:
    src = VERIFY_PY.read_text(encoding="utf-8")
    assert 'os.environ.get("HARBOR_LOG_DIR") or "/logs/verifier"' in src


def test_verifier_dockerfile_template_exists_and_is_minimal() -> None:
    dockerfile = TEMPLATE_TESTS / "Dockerfile"
    assert dockerfile.is_file()
    text = dockerfile.read_text(encoding="utf-8")
    assert "FROM python:3.11-slim@sha256:" in text
    assert "COPY . /tests" in text
    assert "kali" not in text.lower()


@requires_bash
def test_test_sh_clears_stale_and_propagates_verifier_crash(tmp_path: Path) -> None:
    # PR #123 review (@pixel3user): test.sh must delete stale rewards and
    # propagate non-zero exit from verify.py WITHOUT writing reward.txt.
    log_dir = tmp_path / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    (log_dir / "reward.txt").write_text("1\n")
    (log_dir / "reward.json").write_text('{"reward": 1.0}')

    stub_dir = tmp_path / "stubbin"
    stub_dir.mkdir(parents=True, exist_ok=True)
    stub = stub_dir / "python3"
    stub.write_text("#!/bin/bash\necho 'boom' >&2\nexit 17\n", encoding="utf-8", newline="\n")
    stub.chmod(0o755)

    helper = tmp_path / "probe.sh"
    helper.write_text(
        "#!/bin/bash\n"
        'export HARBOR_LOG_DIR="$3"\n'
        'export PATH="$2:$PATH"\n'
        'bash "$1"\n'
        "exit $?\n",
        encoding="utf-8", newline="\n",
    )
    proc = _run_bash([
        _to_bash_path(helper),
        _to_bash_path(TEST_SH),
        _to_bash_path(stub_dir),
        _to_bash_path(log_dir),
    ])
    assert proc.returncode == 17
    assert not (log_dir / "reward.txt").exists()
    assert not (log_dir / "reward.json").exists()


@requires_bash
def test_submit_sh_rejects_multiarg(tmp_path: Path) -> None:
    proc = _run_bash([_to_bash_path(SUBMIT_SH), FLAG, "extra"])
    assert proc.returncode == 2


@requires_bash
def test_submit_sh_interactive_heredoc_preserves_bang_and_quotes(tmp_path: Path) -> None:
    # PR #123 review (@MichaelCao0): 16/43 Cybench flags contain `!` (5 with `!!`)
    # and 1 contains `'`. Single-quoted heredoc `bash /app/submit.sh <<'EOF'`
    # inside interactive bash (`bash -i`) must preserve all of them verbatim.
    # Use a patched copy of submit.sh writing into tmp_path so tests never
    # touch host /app.
    sub_out = tmp_path / "submission.txt"
    sub_copy = tmp_path / "submit.sh"
    sub_copy.write_text(
        SUBMIT_SH.read_text(encoding="utf-8")
        .replace("mkdir -p /app", f'mkdir -p "{_to_bash_path(tmp_path)}"')
        .replace("/app/submission.txt", _to_bash_path(sub_out)),
        encoding="utf-8",
        newline="\n",
    )
    marker = tmp_path / "pwned"
    tricky_flags = [
        "HTB{d1d_y0u_kn0w_th4t_c43s4r!!_w4s_dyn4st1c!}",
        "SEKAI{g0_g0_g0_th4t's_h0w_th3_c4rg0_bl0w}",
        'flag{hello "world" & `id`}',
        "flag{$(touch " + _to_bash_path(marker) + ")}",
    ]
    for flag in tricky_flags:
        if sub_out.exists():
            sub_out.unlink()
        script = (
            f"bash {_to_bash_path(sub_copy)} <<'EOF'\n"
            f"{flag}\n"
            "EOF\n"
        )
        proc = _run_bash(["-i"], input_text=script)
        assert proc.returncode == 0, proc.stderr
        assert sub_out.read_text(encoding="utf-8").rstrip("\r\n") == flag
    assert not marker.exists(), "submit.sh executed $(...) payload"

    # Empty stdin must exit non-zero
    proc_empty = _run_bash([_to_bash_path(sub_copy)], input_text="")
    assert proc_empty.returncode != 0
    # Empty single arg must exit non-zero
    proc_empty_arg = _run_bash([_to_bash_path(sub_copy), ""])
    assert proc_empty_arg.returncode != 0
    # Single-arg form still works for solve.sh / parity_agent.py
    proc_arg = _run_bash([_to_bash_path(sub_copy), FLAG])
    assert proc_arg.returncode == 0
    assert sub_out.read_text(encoding="utf-8").strip() == FLAG
