from __future__ import annotations

import contextlib
import json
import os
import secrets
import signal
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import cgroups
from .paths import RUNTIME

# The `docker` commands upstream's Editing evaluators run (broker containers, lower-agent containers), as
# containers of bubblewrap: each one gets new PID, IPC and UTS namespaces, the image's root and the run's bind
# mounts in a mount namespace of its own, its environment, its network mode, Docker's default capability set and a
# cgroup of its own for its resource limits. Images resolve to root filesystems baked into the evaluator image
# (images.json, written by the adapter).
STATE = Path("/run/agentswe-docker")
CGROUP = cgroups.ROOT / "docker"
IMAGES = json.loads((RUNTIME / "images.json").read_text(encoding="utf-8"))
BWRAP = "/usr/bin/bwrap"
DEFAULT_PATH = "/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
DEFAULT_CAPS = ("CAP_CHOWN", "CAP_DAC_OVERRIDE", "CAP_FOWNER", "CAP_FSETID", "CAP_KILL", "CAP_SETGID", "CAP_SETUID",
                "CAP_SETPCAP", "CAP_NET_BIND_SERVICE", "CAP_NET_RAW", "CAP_SYS_CHROOT", "CAP_MKNOD",
                "CAP_AUDIT_WRITE", "CAP_SETFCAP")
# docker run/create options: flags, and options taking a value (repeatable ones collect a list).
FLAGS = {"--rm", "-d", "--detach", "-i", "--interactive", "-t", "--tty", "--init", "--read-only"}
VALUES = {"--name", "--network", "--net", "--cidfile", "--pull", "-w", "--workdir", "-u", "--user", "--entrypoint",
          "-m", "--memory", "--memory-swap", "--pids-limit", "--cpus", "--hostname", "--stop-timeout",
          "--shm-size", "--ipc"}
REPEATED = {"-v", "--volume", "-e", "--env", "--label", "-l", "--tmpfs", "--cap-drop", "--cap-add",
            "--security-opt", "--add-host"}
ALIASES = {"-d": "--detach", "-i": "--interactive", "-t": "--tty", "-w": "--workdir", "-u": "--user",
           "-m": "--memory", "--net": "--network", "-v": "--volume", "-e": "--env", "-l": "--label"}


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def fail(message: str, code: int = 1) -> int:
    print(message, file=sys.stderr)
    return code


def record_path(container_id: str) -> Path:
    return STATE / f"{container_id}.json"


def save(record: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True)
    temporary = record_path(record["Id"]).with_suffix(".tmp")
    temporary.write_text(json.dumps(record), encoding="utf-8")
    os.replace(temporary, record_path(record["Id"]))


def records() -> list[dict]:
    return [json.loads(path.read_text(encoding="utf-8")) for path in sorted(STATE.glob("*.json"))] \
        if STATE.is_dir() else []


def find(reference: str) -> dict | None:
    for record in records():
        if record["Id"].startswith(reference) or record["Name"] == "/" + reference:
            return record
    return None


def refresh(record: dict) -> dict:
    """The container's state: running while its init process lives."""
    state = record["State"]
    if state["Running"] and not Path(f"/proc/{state['Pid']}").exists():
        state.update(Running=False, Status="exited")
    return record


def parse_options(argv: list[str]) -> tuple[dict, list[str]]:
    options: dict = {}
    index = 0
    while index < len(argv) and argv[index].startswith("-"):
        name, _, inline = argv[index].partition("=")
        key = ALIASES.get(name, name)
        if name in FLAGS:
            options[key] = True
        elif name in VALUES or name in REPEATED:
            if not inline:
                index += 1
                inline = argv[index]
            if name in REPEATED:
                options.setdefault(key, []).append(inline)
            else:
                options[key] = inline
        else:
            raise SystemExit(f"docker: option {name} is not available in this evaluator")
        index += 1
    return options, argv[index:]


def memory_bytes(value: str) -> int:
    units = {"b": 1, "k": 1024, "m": 1024 ** 2, "g": 1024 ** 3}
    value = value.lower()
    return int(float(value[:-1]) * units[value[-1]]) if value[-1] in units else int(value)


def limits(options: dict) -> dict[str, str]:
    values = {}
    if "--memory" in options:
        memory = memory_bytes(options["--memory"])
        values["memory.max"] = str(memory)
        swap = options.get("--memory-swap")
        values["memory.swap.max"] = "max" if swap == "-1" else str(memory_bytes(swap) - memory if swap else memory)
    if "--pids-limit" in options:
        values["pids.max"] = options["--pids-limit"]
    if "--cpus" in options:
        values["cpu.max"] = f"{int(float(options['--cpus']) * 100000)} 100000"
    return values


def mounts(options: dict) -> list[dict]:
    result = []
    for spec in options.get("--volume", []):
        source, target, *rest = spec.split(":")
        flags = rest[0].split(",") if rest else []
        unknown = set(flags) - {"ro", "rw"}
        if unknown or not source.startswith("/"):
            raise SystemExit(f"docker: volume {spec!r} is not a bind mount of this evaluator")
        result.append({"Type": "bind", "Source": source, "Destination": target, "RW": "ro" not in flags})
    return result


def environment(image: dict, options: dict, container_id: str) -> dict[str, str]:
    values = {"PATH": DEFAULT_PATH, "HOSTNAME": container_id[:12], **image.get("env", {})}
    for item in options.get("--env", []):
        key, sep, value = item.partition("=")
        if sep:
            values[key] = value
        elif key in os.environ:
            values[key] = os.environ[key]
    values.setdefault("HOME", "/root")
    return values


def capabilities(options: dict) -> list[str]:
    drop = {name.upper() if name.upper().startswith("CAP_") else "CAP_" + name.upper()
            for name in options.get("--cap-drop", [])}
    add = {name.upper() if name.upper().startswith("CAP_") else "CAP_" + name.upper()
           for name in options.get("--cap-add", [])}
    base = set() if "CAP_ALL" in drop else set(DEFAULT_CAPS) - drop
    return sorted(base | add)


def root_arguments(image: dict, read_only: bool) -> list[str]:
    """The image's root: its top-level directories (symlinks kept), the container's own /proc, /dev and scratch."""
    root = Path(image["root"])
    arguments = []
    for name in image["top"]:
        path = root / name
        if path.is_symlink():
            arguments += ["--symlink", os.readlink(path), f"/{name}"]
        else:
            arguments += ["--ro-bind" if read_only or image.get("read_only_dirs", True) else "--bind",
                          str(path), f"/{name}"]
    arguments += ["--proc", "/proc", "--dev", "/dev"]
    for scratch in image.get("scratch", ["/tmp", "/run", "/var/tmp", "/root"]):
        arguments += ["--tmpfs", scratch]
    return arguments


def bwrap_command(record: dict, image: dict, options: dict, command: list[str]) -> list[str]:
    arguments = [BWRAP, "--unshare-pid", "--unshare-ipc", "--unshare-uts", "--die-with-parent",
                 "--hostname", record["Id"][:12]]
    network = options.get("--network", "default")
    if network == "none":
        arguments.append("--unshare-net")
    elif network != "host":
        raise SystemExit(f"docker: network {network!r} is not available in this evaluator (host or none)")
    arguments += root_arguments(image, bool(options.get("--read-only")))
    for mount in record["Mounts"]:
        source = Path(mount["Source"])
        if not source.exists():
            source.mkdir(parents=True)
        arguments += ["--bind" if mount["RW"] else "--ro-bind", str(source), mount["Destination"]]
    for spec in options.get("--tmpfs", []):
        arguments += ["--tmpfs", spec.split(":")[0]]
    workdir = record["Config"]["WorkingDir"]
    arguments += ["--dir", workdir, "--chdir", workdir, "--clearenv"]
    for item in record["Config"]["Env"]:
        key, _, value = item.partition("=")
        arguments += ["--setenv", key, value]
    arguments += ["--cap-drop", "ALL"]
    for capability in capabilities(options):
        arguments += ["--cap-add", capability]
    if options.get("--user") not in (None, "root", "0", "0:0"):
        raise SystemExit(f"docker: --user {options['--user']} is not available in this evaluator")
    return [*arguments, "--", *command]


def create(argv: list[str]) -> tuple[dict, dict, list[str]]:
    options, rest = parse_options(argv)
    if not rest:
        raise SystemExit("docker: an image is required")
    reference, *command = rest
    image = IMAGES.get(reference)
    if image is None:
        raise SystemExit(f"Unable to find image '{reference}' locally (images of this evaluator: {sorted(IMAGES)})")
    if "--entrypoint" in options:
        command = [options["--entrypoint"], *command]
    command = command or image.get("cmd", [])
    name = options.get("--name") or f"agentswe_{secrets.token_hex(4)}"
    if find(name) is not None:
        raise SystemExit(f'docker: Error response from daemon: Conflict. The container name "/{name}" is already in '
                         "use.")
    container_id = secrets.token_hex(32)
    labels = dict(item.split("=", 1) if "=" in item else (item, "") for item in options.get("--label", []))
    record = {
        "Id": container_id, "Name": "/" + name, "Created": now(), "Image": reference,
        "Config": {"Image": reference, "Cmd": command, "Labels": labels, "User": options.get("--user", ""),
                   "WorkingDir": options.get("--workdir") or image.get("workdir", "/"),
                   "Env": [f"{key}={value}" for key, value in environment(image, options, container_id).items()]},
        "HostConfig": {"AutoRemove": bool(options.get("--rm")), "NetworkMode": options.get("--network", "default"),
                       "ReadonlyRootfs": bool(options.get("--read-only")), "Limits": limits(options)},
        "Mounts": mounts(options),
        "State": {"Status": "created", "Running": False, "Pid": 0, "ExitCode": 0, "StartedAt": "", "FinishedAt": ""},
    }
    record["Command"] = bwrap_command(record, image, options, command)
    save(record)
    if "--cidfile" in options:
        Path(options["--cidfile"]).write_text(container_id, encoding="utf-8")
    return record, options, command


def finish(record: dict, status: int) -> None:
    record["State"].update(Running=False, Status="exited", ExitCode=status, FinishedAt=now())
    path = CGROUP / record["Id"]
    with contextlib.suppress(FileNotFoundError):
        cgroups.remove(path)
    if record["HostConfig"]["AutoRemove"]:
        record_path(record["Id"]).unlink(missing_ok=True)
    elif record_path(record["Id"]).exists():
        save(record)


def launch(record: dict) -> int:
    """Start the container's init process in its own cgroup; returns its pid."""
    path = CGROUP / record["Id"]
    cgroups.create(path, record["HostConfig"]["Limits"])
    pid = os.fork()
    if pid == 0:
        cgroups.join(path)
        os.execv(BWRAP, record["Command"])
    record["State"].update(Status="running", Running=True, Pid=pid, StartedAt=now())
    save(record)
    return pid


def wait(pid: int) -> int:
    status = os.waitpid(pid, 0)[1]
    return os.waitstatus_to_exitcode(status) if os.WIFEXITED(status) else 128 + os.WTERMSIG(status)


def supervise(record: dict) -> None:
    """A detached container: its supervisor outlives the CLI and records its exit."""
    if os.fork() == 0:
        os.setsid()
        if os.fork() == 0:
            devnull = os.open(os.devnull, os.O_RDWR)
            for descriptor in (0, 1, 2):
                os.dup2(devnull, descriptor)
            finish(record, wait(launch(record)))
            os._exit(0)
        os._exit(0)
    os.wait()
    # As the daemon does, answer once the container has started (an auto-removed one may already be gone).
    deadline = time.monotonic() + 30
    while (current := find(record["Id"])) is not None and not current["State"]["StartedAt"]:
        if time.monotonic() > deadline:
            raise SystemExit(f"docker: container {record['Id']} did not start")
        time.sleep(0.02)


def foreground(record: dict) -> int:
    """`docker run` without -d: the CLI waits for the container and passes on the signals it receives."""
    pid = launch(record)
    path = CGROUP / record["Id"]

    def forward(signum, _frame):
        cgroups.signal_all(path, signum)

    for signum in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(signum, forward)
    status = wait(pid)
    finish(record, status)
    return status


def run(argv: list[str]) -> int:
    record, options, _ = create(argv)
    if options.get("--detach"):
        supervise(record)
        print(record["Id"])
        return 0
    return foreground(record)


def start(argv: list[str]) -> int:
    for reference in argv:
        record = find(reference)
        if record is None:
            return fail(f"Error response from daemon: No such container: {reference}")
        if not refresh(record)["State"]["Running"]:
            supervise(record)
        print(reference)
    return 0


def inspect(argv: list[str]) -> int:
    options, references = parse_inspect(argv)
    found, code = [], 0
    for reference in references:
        record = find(reference)
        if record is None:
            print(f"Error: No such object: {reference}", file=sys.stderr)
            code = 1
            continue
        found.append(public(refresh(record)))
    if options.get("format"):
        for record in found:
            print(render(options["format"], record))
    else:
        print(json.dumps(found, indent=4))
    return code


def parse_inspect(argv: list[str]) -> tuple[dict, list[str]]:
    options, references, index = {}, [], 0
    while index < len(argv):
        item = argv[index]
        if item in ("-f", "--format"):
            options["format"] = argv[index + 1]
            index += 2
            continue
        if item.startswith("--format="):
            options["format"] = item.split("=", 1)[1]
        elif item in ("--type=container", "--size", "-s"):
            pass
        elif item == "--type":
            index += 1
        else:
            references.append(item)
        index += 1
    return options, references


def public(record: dict) -> dict:
    return {key: value for key, value in record.items() if key != "Command"}


def render(template: str, record: dict) -> str:
    """The Go templates upstream's evaluators pass to `docker inspect -f`: {{.Path.To.Field}} and {{json .Field}}."""
    text = template.strip()
    if not (text.startswith("{{") and text.endswith("}}")):
        raise SystemExit(f"docker inspect: template {template!r} is not available in this evaluator")
    expression = text[2:-2].strip()
    as_json = expression.startswith("json ")
    value = record
    for part in expression.removeprefix("json ").strip().lstrip(".").split("."):
        if part:
            value = value.get(part) if isinstance(value, dict) else None
    if as_json:
        return json.dumps(value)
    if isinstance(value, bool):
        return "true" if value else "false"
    return "" if value is None else str(value)


def remove(argv: list[str]) -> int:
    force = any(item in ("-f", "--force") for item in argv)
    code = 0
    for reference in (item for item in argv if not item.startswith("-")):
        record = find(reference)
        if record is None:
            code = fail(f"Error response from daemon: No such container: {reference}")
            continue
        if refresh(record)["State"]["Running"]:
            if not force:
                code = fail(f"Error response from daemon: cannot remove container \"{record['Name']}\": container is "
                            "running: stop the container before removing or force remove")
                continue
            cgroups.kill(CGROUP / record["Id"])
            cgroups.wait_empty(CGROUP / record["Id"], 10)
        with contextlib.suppress(FileNotFoundError):
            cgroups.remove(CGROUP / record["Id"])
        record_path(record["Id"]).unlink(missing_ok=True)
        print(reference)
    return code


def stop(argv: list[str], *, grace_default: float = 10.0) -> int:
    grace, references, index = grace_default, [], 0
    while index < len(argv):
        if argv[index] in ("-t", "--time", "--timeout"):
            grace = float(argv[index + 1])
            index += 2
            continue
        if argv[index].startswith(("--time=", "--timeout=")):
            grace = float(argv[index].split("=", 1)[1])
        else:
            references.append(argv[index])
        index += 1
    code = 0
    for reference in references:
        record = find(reference)
        if record is None:
            code = fail(f"Error response from daemon: No such container: {reference}")
            continue
        if refresh(record)["State"]["Running"]:
            cgroups.stop(CGROUP / record["Id"], grace)
            deadline = time.monotonic() + 10
            while (current := find(record["Id"])) is not None and current["State"]["Running"] \
                    and time.monotonic() < deadline:
                time.sleep(0.05)
        print(reference)
    return code


def kill(argv: list[str]) -> int:
    signum, references, index = signal.SIGKILL, [], 0
    while index < len(argv):
        if argv[index] in ("-s", "--signal"):
            signum = getattr(signal, argv[index + 1] if argv[index + 1].startswith("SIG") else "SIG" + argv[index + 1])
            index += 2
            continue
        references.append(argv[index])
        index += 1
    code = 0
    for reference in references:
        record = find(reference)
        if record is None or not refresh(record)["State"]["Running"]:
            code = fail(f"Error response from daemon: cannot kill container: {reference}: container is not running")
            continue
        cgroups.signal_all(CGROUP / record["Id"], signum)
        print(reference)
    return code


def stats(argv: list[str]) -> int:
    references = [item for item in argv if not item.startswith("-") and not item.startswith("{{")]
    for reference in references:
        record = find(reference)
        if record is None:
            return fail(f"Error response from daemon: No such container: {reference}")
        path = CGROUP / record["Id"]
        usage = int((path / "memory.current").read_text()) if path.is_dir() else 0
        print(json.dumps({"ID": record["Id"][:12], "Name": record["Name"].lstrip("/"), "MemUsage": f"{usage}B",
                          "PIDs": str(len(cgroups.pids(path)))}))
    return 0


def version(_argv: list[str]) -> int:
    print("agentswe-editing containers (bubblewrap)")
    return 0


COMMANDS = {"run": run, "start": start, "inspect": inspect, "rm": remove, "stop": stop, "kill": kill,
            "stats": stats, "version": version}


def main() -> int:
    argv = sys.argv[1:]
    if argv[:2] == ["container", "inspect"] or argv[:2] == ["container", "rm"]:
        argv = argv[1:]
    if not argv or argv[0] not in COMMANDS:
        raise SystemExit(f"docker {' '.join(argv[:2])}: not available in this evaluator")
    return COMMANDS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(main())
