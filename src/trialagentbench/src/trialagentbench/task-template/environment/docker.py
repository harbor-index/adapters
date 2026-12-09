#!/usr/bin/env python3
"""A stand-in for the `docker` command that upstream's code session calls (stdlib only).

Upstream starts each analysis session with `docker run` and drives it with `docker exec`,
`inspect` and `rm`. A task's container cannot start another container, so this program
answers those calls by running the same worker in this container, as an unprivileged user,
in directories of its own: /workspace, /evidence and /scratch-seed, moved below $DOCKER_HOST
when that is set. Of Docker's limits only the process count and the file size apply to the
worker: the task container's own limits apply to everything else.
"""

import contextlib
import ctypes
import json
import os
import pathlib
import re
import subprocess
import sys
import time
import zlib

# The user id (and group id) analysis code runs as. The kernel counts the process limit per user
# across all containers of a host, so each container takes its own, from its host name, within
# the 16 bits that a container with remapped users has. Upstream's session also runs as a user
# the image does not know.
USER = 10000 + zlib.crc32(os.uname().nodename.encode()) % 50000
ROOT = os.environ.get("DOCKER_HOST", "")
DIRECTORIES = ("/workspace", "/evidence", "/scratch-seed")
# Directories any user may write to.
SHARED = ("/tmp", "/var/tmp", "/run/lock", "/dev/shm", "/dev/mqueue")
AS_USER = ["setpriv", f"--reuid={USER}", f"--regid={USER}", "--clear-groups"]
UNPRIVILEGED = [*AS_USER, "--no-new-privs", "--inh-caps=-all", "--bounding-set=-all"]
NO_VALUE = ("--rm", "--interactive", "--read-only", "--force")


def quiet(*command):
    subprocess.run(command, check=False, capture_output=True)


def moved(text):
    for directory in DIRECTORIES:
        text = text.replace(directory, ROOT + directory)
    return text


def status(pid):
    """The fields of /proc/PID/status; none if the process is gone."""
    with contextlib.suppress(OSError):
        # A process chooses its own name, in any bytes. The name is the first line, so of two
        # lines for one field the later, the kernel's own, counts.
        text = pathlib.Path(f"/proc/{pid}/status").read_text(errors="replace")
        return dict(line.split(":\t", 1) for line in text.split("\n") if ":\t" in line)
    return {}


def alive(pid, user=None):
    """Whether the process exists and is no zombie; with ``user``, also whether it is that user's."""
    fields = status(pid)
    mine = user is None or fields.get("Uid", "").split()[:1] == [str(user)]
    return mine and fields.get("State", "Z")[0] != "Z"


def sandbox_processes():
    return [pid for pid in os.listdir("/proc") if pid.isdigit() and alive(pid, USER)]


def kill_sandbox():
    # One kill(-1) by the user itself reaches all its processes and cancels any fork under way.
    # It comes before the look at /proc: a process whose first thread has ended reads as a
    # zombie there while its other threads run on.
    for _ in range(100):
        if (child := os.fork()) == 0:
            with contextlib.suppress(OSError):
                os.setgroups([])
                os.setgid(USER)
                os.setuid(USER)
                os.kill(-1, 9)
            os._exit(0)
        os.waitpid(child, 0)
        if not sandbox_processes():
            return
        time.sleep(0.05)


def reset():
    """Leave nothing of a session, as a removed container does: no process, IPC object or file."""
    kill_sandbox()
    quiet(*AS_USER, "ipcrm", "--all")
    # rm and find walk trees of any depth with few descriptors; shutil.rmtree does not.
    shared = [directory for directory in SHARED if pathlib.Path(directory).is_dir()]
    owned = ["-mindepth", "1", "-uid", str(USER), "-prune"]
    quiet("find", *shared, *owned, "-exec", "rm", "-rf", "{}", "+")
    quiet("rm", "-rf", "--", *map(moved, DIRECTORIES))


def counters(worker):
    """CPU microseconds, peak memory bytes and peak process count: the container's, else the worker's."""
    cgroup = pathlib.Path("/sys/fs/cgroup")
    try:
        usec = re.findall(
            r"^usage_usec (\d+)", (cgroup / "cpu.stat").read_text(), re.MULTILINE
        )
        peaks = [
            int((cgroup / name).read_text()) for name in ("memory.peak", "pids.peak")
        ]
        return int(usec[0]), *peaks
    except (OSError, IndexError):  # no such cgroup files (gVisor)
        times = (
            pathlib.Path(f"/proc/{worker}/stat").read_text().rpartition(")")[2].split()
        )
        usec = sum(map(int, times[11:15])) * 1_000_000 // os.sysconf("SC_CLK_TCK")
        peak = int(status(worker).get("VmHWM", "0").split()[0]) * 1024
        return usec, max(1, peak), max(1, len(sandbox_processes()))


def parse(arguments):
    options = {}
    while arguments[0].startswith("--"):
        skip = 1 if arguments[0] in NO_VALUE else 2
        options.setdefault(arguments[0], []).extend(arguments[1:skip])
        arguments = arguments[skip:]
    return options, arguments


def run(arguments):
    options, (_image, *command) = parse(arguments)
    reset()
    for mount in options["--mount"]:
        fields = dict(field.partition("=")[::2] for field in mount.split(","))
        destination = moved(fields["dst"])
        subprocess.run(["cp", "-R", fields["src"], destination], check=True)
        subprocess.run(["chmod", "-R", "a+rX,go-w", destination], check=True)
    workspace = moved(options["--workdir"][0])
    os.makedirs(workspace)
    os.chown(workspace, USER, USER)
    os.chmod(workspace, 0o770)
    tmpfs = next(
        tmpfs for tmpfs in options["--tmpfs"] if tmpfs.startswith("/workspace:")
    )
    megabytes = int(re.findall(r"size=(\d+)m", tmpfs)[0])
    limits = [
        f"--nproc={options['--pids-limit'][0]}",
        f"--fsize={megabytes << 20}",
        "--core=0",
    ]
    image_environment = pathlib.Path("/etc/executor.env").read_text().splitlines()
    environment = dict(line.split("=", 1) for line in image_environment)
    environment.update(moved(value).split("=", 1) for value in options["--env"])
    # PR_SET_CHILD_SUBREAPER: this process reaps what a container's PID 1 would.
    ctypes.CDLL(None).prctl(36, 1, 0, 0, 0)
    # The worker keeps our standard streams: upstream holds their other ends and signals
    # our process group.
    command = ["prlimit", *limits, *UNPRIVILEGED, *map(moved, command)]
    worker = subprocess.Popen(command, env=environment, cwd=workspace)
    with contextlib.suppress(
        OSError
    ):  # what the worker starts inherits this; not allowed everywhere
        pathlib.Path(f"/proc/{worker.pid}/oom_score_adj").write_text("1000")
    state = {
        "stand_in": os.getpid(),
        "worker": worker.pid,
        "usec": counters(worker.pid)[0],
    }
    pathlib.Path(f"/run/{options['--name'][0]}.json").write_text(json.dumps(state))
    code = 0
    while True:
        try:
            pid, wait_status = os.wait()
        except ChildProcessError:
            sys.exit(code)
        if pid == worker.pid:  # a container ends with its first process
            code = os.waitstatus_to_exitcode(wait_status)
            kill_sandbox()


def main(command, *arguments):
    if command == "image":
        # inspect --format {{.Id}} IMAGE: the session runs in this image
        return print("sha256:" + "0" * 64)
    if command == "run":
        return run(arguments)
    options, (name, *rest) = parse(list(arguments))
    file = pathlib.Path(f"/run/{name}.json")
    state = json.loads(file.read_text()) if file.exists() else None
    running = state is not None and alive(state["worker"])
    if command == "inspect":  # --format {{.State.Running}} NAME
        return print(str(running).lower()) if state else sys.exit(1)
    if command == "rm" and state:  # --force NAME
        reset()
        while alive(state["stand_in"]):  # it ends with the worker
            time.sleep(0.01)
        return file.unlink()
    if command == "exec":
        if not running:
            sys.exit(f"Error response from daemon: No such container: {name}")
        if rest[0] == "/bin/cat":
            # The three cgroup files upstream reads for usage, counted from the session's start.
            usec, memory, processes = counters(state["worker"])
            return print(f"usage_usec {usec - state['usec']}\n{memory}\n{processes}")
        # The archive of scratch/, made as the sandbox user: it reads nothing the worker
        # could not. Scratch that cannot be saved ends the session, as a container that
        # ended itself does.
        cwd = moved(options["--workdir"][0])
        archive = subprocess.run(
            [*UNPRIVILEGED, *map(moved, rest)], check=False, cwd=cwd
        )
        if archive.returncode:
            main("rm", name)
            sys.exit(f"Error response from daemon: No such container: {name}")


if __name__ == "__main__":
    main(*sys.argv[1:])
