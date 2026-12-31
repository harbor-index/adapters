#!/usr/bin/env python3
"""Grade the program /app/src/solution.py on the hidden tests of a CodeAssay task.

Run pytest under nobody with the CodeAssay environment and time limit. The supervisor
checks the collected test IDs and phase reports separately from diagnostic output.
The plugin shares Python state with the submission, so this does not isolate pytest
from arbitrary in-process changes. Supervisor and cleanup errors leave no reward.
"""

import ctypes
import json
import os
import pwd
import shutil
import signal
import socket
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
PR_SET_CHILD_SUBREAPER = 36


def adopt_descendants() -> None:
    """Have Linux reparent this verifier's orphaned workers to us."""
    libc = ctypes.CDLL(None, use_errno=True)
    if libc.prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


def children() -> list[int]:
    # The pytest process has already been waited for. Only its descendants
    # can remain in this single-purpose, single-threaded supervisor.
    while True:
        try:
            pid, _ = os.waitpid(-1, os.WNOHANG)
        except ChildProcessError:
            return []
        if pid == 0:
            with open("/proc/thread-self/children") as f:
                return [int(child) for child in f.read().split()]


def kill_leftovers() -> None:
    """Keep the supervisor privileged. Never signal a UID or process group."""
    for _ in range(50):
        pending = children()
        if not pending:
            return
        for pid in pending:
            # Direct children cannot have their PIDs reused before we reap them.
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        time.sleep(0.1)
    if children():
        raise RuntimeError("cleanup failed: task processes remain after 50 sweeps")


class Reports:
    def __init__(self, channel):
        self.channel = channel
        self.collected = []
        self.phases = []

    def pytest_itemcollected(self, item):
        self.collected.append(item.nodeid)

    def pytest_collection_finish(self):
        # Commit to the collected IDs before the first test runs.
        self.channel.sendall(json.dumps(self.collected).encode())

    def pytest_runtest_logreport(self, report):
        self.phases.append([report.nodeid, report.when, report.outcome])


def run_tests(fd: int) -> int:
    with socket.socket(fileno=fd) as channel:
        channel.set_inheritable(False)
        reports = Reports(channel)
        code = pytest.main(
            ["-q", "--disable-warnings", "-p", "no:cacheprovider", "tests"],
            plugins=[reports],
        )
        if code == 0:
            channel.sendall(json.dumps(reports.phases).encode())
        return code


def read_packet(channel):
    data, _, flags, _ = channel.recvmsg(65536)
    if flags & socket.MSG_TRUNC:
        raise ValueError("truncated pytest report")
    return json.loads(data.decode())


def complete(channel) -> bool:
    # The worker and its descendants are gone. Require exactly two packets.
    channel.setblocking(False)
    try:
        ids = read_packet(channel)
        phases = read_packet(channel)
        if channel.recv(1):
            return False
    except (ValueError, RecursionError, BlockingIOError, ConnectionResetError):
        return False
    if not isinstance(ids, list) or not ids:
        return False
    if not all(isinstance(i, str) and i.startswith("tests/test_solution.py::") for i in ids):
        return False
    return len(set(ids)) == len(ids) and phases == [
        [i, phase, "passed"] for i in ids for phase in ("setup", "call", "teardown")
    ]


def stage() -> None:
    shutil.rmtree(WORK, ignore_errors=True)
    for sub in ("src", "tests", "home", "tmp"):
        os.makedirs(os.path.join(WORK, sub))
    shutil.copy(PROGRAM, os.path.join(WORK, "src", "solution.py"))
    for name in sorted(os.listdir(SUITE)):
        if name.endswith(".py"):
            shutil.copy(os.path.join(SUITE, name), os.path.join(WORK, "tests", name))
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
    adopt_descendants()
    reader, writer = socket.socketpair(type=socket.SOCK_SEQPACKET)
    with reader, writer:
        try:
            p = subprocess.run(
                [sys.executable, __file__, str(writer.fileno())],
                pass_fds=(writer.fileno(),),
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
        writer.close()
        valid = p.returncode == 0 and complete(reader)
    print(p.stdout, end="")
    print(p.stderr, end="", file=sys.stderr)
    print(f"pytest exit code: {p.returncode}")
    return valid


def main() -> None:
    print(f"Python {sys.version.split()[0]}, pytest {pytest.__version__}")
    # The program under test runs as nobody. It must not be able to write a reward, so the log
    # directory is closed to other users until all of its processes have been stopped.
    mode = stat.S_IMODE(os.stat(LOGS).st_mode)
    os.chmod(LOGS, 0o700)
    reward = int(grade())
    os.chmod(LOGS, mode)
    with open(os.path.join(LOGS, "reward.txt"), "w", encoding="utf-8") as fh:
        fh.write(f"{reward}\n")
    print(f"reward: {reward}")


if __name__ == "__main__":
    if len(sys.argv) == 2:
        sys.exit(run_tests(int(sys.argv[1])))
    main()
