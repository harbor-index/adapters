#!/usr/bin/env python3
"""Grade the program /app/src/solution.py on the hidden tests of a CodeAssay task.

Staging, command and time limit are those of ``run_suite`` in ``scripts/ext/r3_run.py`` of CodeAssay:
the program as ``src/solution.py``, the test files of the suite in ``tests/``, a ``conftest.py`` that
puts the directory on ``sys.path``, and ``python -m pytest -q --disable-warnings -p no:cacheprovider
tests`` with a limit of 180 seconds. As in the grading container of CodeAssay
(``container/grade/worker.py``), pytest runs as the user ``nobody`` in a new directory with an
environment that holds only PATH, HOME, TMPDIR, PYTHONHASHSEED=0 and PYTHONDONTWRITEBYTECODE=1, and
every process of ``nobody`` is stopped afterwards.

A final sentinel test must fail. Reward 1 requires that single failure and at least one pass.
This rejects a premature exit with a fabricated success line. A missing program is graded 0.

An exception in this script means that the grading broke, not that the program failed. It is not
caught: no reward is written and the script exits with an error.
"""

import os
import pwd
import re
import shutil
import signal
import stat
import subprocess
import sys
import time

import pytest

PROGRAM = "/app/src/solution.py"
SUITE = "/tests/tests_hidden"
WORK = "/tmp/grade"
LOGS = "/logs/verifier"
LIMIT = 180
PATH = "/usr/local/bin:/usr/local/sbin:/usr/sbin:/usr/bin:/sbin:/bin"
NOBODY = pwd.getpwnam("nobody")
SENTINEL = "test_zz_sentinel.py"
CLOSING = re.compile(r"^\d+ [^\n]+ in \d+\.\d+s(?: \([^\n]+\))?$", re.MULTILINE)
EXPECTED = re.compile(r"1 failed, [1-9]\d* passed(?:, \d+ warnings?)? in .+")


def kill_leftovers() -> None:
    """Stop nobody's processes, or fail grading after 50 unsuccessful sweeps.

    Only the cleanup child may be signalled by a process running as nobody.
    A process stuck in kernel sleep or still forking must not cause an endless loop.
    Exhaustion is an infrastructure error, so no reward is written.
    """
    for _ in range(50):
        pid = os.fork()
        if pid == 0:
            os.setgroups([])
            os.setgid(NOBODY.pw_gid)
            os.setuid(NOBODY.pw_uid)
            try:
                os.kill(-1, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            os._exit(0)
        _, status = os.waitpid(pid, 0)
        if os.WIFEXITED(status) and os.WEXITSTATUS(status):
            raise RuntimeError("cleanup child failed")
        # kill(-1) can succeed even when only unrelated processes remain.
        for entry in os.scandir("/proc"):
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid == NOBODY.pw_uid:
                    with open(entry.path + "/stat") as f:
                        if f.read().rsplit(")", 1)[1].split()[0] != "Z":
                            break
            except (FileNotFoundError, ProcessLookupError):
                continue
        else:
            return
        time.sleep(0.1)  # Allow killed processes to exit before checking again.
    # The final wait may have let the last live process exit. Do not kill again.
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid == NOBODY.pw_uid:
                with open(entry.path + "/stat") as f:
                    if f.read().rsplit(")", 1)[1].split()[0] != "Z":
                        break
        except (FileNotFoundError, ProcessLookupError):
            continue
    else:
        return
    raise RuntimeError("cleanup failed: nobody processes remain after 50 sweeps")


def stage() -> None:
    shutil.rmtree(WORK, ignore_errors=True)
    for sub in ("src", "tests", "home", "tmp"):
        os.makedirs(os.path.join(WORK, sub))
    shutil.copy(PROGRAM, os.path.join(WORK, "src", "solution.py"))
    for name in sorted(os.listdir(SUITE)):
        if name.endswith(".py"):
            shutil.copy(os.path.join(SUITE, name), os.path.join(WORK, "tests", name))
    with open(os.path.join(WORK, "tests", SENTINEL), "w", encoding="utf-8") as fh:
        fh.write("def test_sentinel():\n    assert False\n")
    with open(os.path.join(WORK, "conftest.py"), "w", encoding="utf-8") as fh:
        fh.write("import os, sys\nsys.path.insert(0, os.path.dirname(__file__))\n")
    for folder, _, files in os.walk(WORK):
        for path in (folder, *(os.path.join(folder, name) for name in files)):
            os.chown(path, NOBODY.pw_uid, NOBODY.pw_gid)


def grade() -> bool:
    if not os.path.isfile(PROGRAM):
        print(f"{PROGRAM} is not a file")
        return False
    stage()
    env = {
        "PATH": PATH,
        "PYTHONHASHSEED": "0",
        "HOME": os.path.join(WORK, "home"),
        "TMPDIR": os.path.join(WORK, "tmp"),
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    try:
        p = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--disable-warnings", "-p", "no:cacheprovider", "tests"],
            check=False,
            cwd=WORK,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=LIMIT,
            env=env,
            user=NOBODY.pw_uid,
            group=NOBODY.pw_gid,
            extra_groups=[],
            start_new_session=True,
        )
    except subprocess.TimeoutExpired:
        print(f"time limit of {LIMIT} s reached")
        return False
    finally:
        kill_leftovers()
    print(p.stdout, end="")
    print(p.stderr, end="", file=sys.stderr)
    print(f"pytest exit code: {p.returncode}")
    summaries = CLOSING.findall(p.stdout)
    return (
        p.returncode == 1
        and len(summaries) == 1
        and EXPECTED.fullmatch(summaries[0]) is not None
        and f"FAILED tests/{SENTINEL}::test_sentinel - assert False" in p.stdout.splitlines()
    )


def main() -> None:
    print(f"Python {sys.version.split()[0]}, pytest {pytest.__version__}")
    # The program under test runs as nobody. It must not be able to write a reward, so the log
    # directory is closed to other users until all of its processes have been stopped.
    mode = stat.S_IMODE(os.stat(LOGS).st_mode)
    os.chmod(LOGS, 0o700)
    try:
        reward = int(grade())
    finally:
        os.chmod(LOGS, mode)
    with open(os.path.join(LOGS, "reward.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"{reward}\n")
    print(f"reward: {reward}")


if __name__ == "__main__":
    main()
