"""Run Battlesnake submissions in disposable per-player Docker sandboxes."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import subprocess
from types import MethodType, SimpleNamespace
import uuid

from .native_runner import credential_name, ROLE_LABEL, RUN_LABEL
from .submissions import _container_id, _copy_archive, safe_player_name


VERSION = "battlesnake-private-http-v1"
MAX_WORKSPACE = 256 * 1024 * 1024
RELAY = Path(__file__).with_name("battlesnake_http.py").read_text()
VALIDATION = """
import os, stat, sys
mode = sys.argv[1]
if mode == "list":
    print("\\n".join(os.listdir(".")))
elif mode == "source":
    try:
        fd = os.open("main.py", os.O_RDONLY | os.O_NONBLOCK)
    except OSError:
        sys.exit(0)
    with os.fdopen(fd, "rb") as stream:
        if stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            sys.stdout.buffer.write(stream.read(256 * 1024 * 1024))
"""


def docker(*args, timeout=60, **kwargs):
    return subprocess.run(
        ["docker", *args], check=True, timeout=timeout, capture_output=True, **kwargs
    ).stdout


def remove_worker(container_id):
    try:
        docker("rm", "-f", container_id, timeout=30)
    except subprocess.CalledProcessError:
        # --rm may already have disposed of a seat that ended on its own.
        if docker("ps", "-aq", "--no-trunc", "--filter", f"id={container_id}").strip():
            raise


def close_relay(process):
    try:
        process.wait(timeout=2)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


def start_relay(grader, worker, port, stack):
    # Binary pipes connect only this seat and this loopback listener. Neither
    # sandbox joins a shared network, and neither gets the Docker socket.
    reverse_read, reverse_write = os.pipe()
    with (
        os.fdopen(reverse_read, "rb") as inbound,
        os.fdopen(reverse_write, "wb") as outbound,
    ):
        prefix = ["docker", "exec", "-i"]
        command = ["/usr/bin/python3", "-I", "-S", "-u", "-c", RELAY]
        client = subprocess.Popen(
            [*prefix, worker, *command, "player", str(port)],
            stdin=subprocess.PIPE,
            stdout=outbound,
            stderr=subprocess.DEVNULL,
        )
        stack.callback(close_relay, client)
        try:
            server = subprocess.Popen(
                [*prefix, grader, *command, "engine", str(port)],
                stdin=inbound,
                stdout=client.stdin,
                stderr=subprocess.DEVNULL,
            )
            stack.callback(close_relay, server)
        finally:
            client.stdin.close()


class FrozenSource:
    """Supply the pinned validator's two reads from an unstarted clean seat."""

    def __init__(self, worker):
        self.container_id = worker

    def execute(self, command):
        mode = {"ls": "list", "cat main.py": "source"}[command]
        data = docker(
            "exec",
            self.container_id,
            "/usr/bin/python3",
            "-I",
            "-S",
            "-c",
            VALIDATION,
            mode,
        )
        return {"returncode": 0, "output": data.decode("utf-8", errors="replace")}


def install_battlesnake_isolation(arena, image_id, run_id, records):
    grader = _container_id(arena.environment)
    native_validate = arena.validate_code
    native_run = arena.run_round
    seats = {}
    live_workers = set()
    resources = None
    round_receipt = None

    def release(worker):
        if worker in live_workers:
            remove_worker(worker)
            live_workers.remove(worker)

    def validate(_self, player):
        name = safe_player_name(player.name)
        archive = _copy_archive(_container_id(player.environment), ".", MAX_WORKSPACE)
        # The bot can use the pinned native toolchain, including Rust under
        # /root. Container root has no capabilities or host mounts.
        worker = (
            docker(
                "run",
                "-d",
                "--rm",
                "--init",
                "--network",
                "none",
                "--read-only",
                "--cap-drop",
                "ALL",
                "--security-opt",
                "no-new-privileges",
                "--pids-limit",
                "256",
                "--memory",
                "1g",
                "--memory-swap",
                "1g",
                "--cpus",
                "2",
                "--ulimit",
                "nofile=1024:1024",
                "--log-driver",
                "none",
                "--name",
                "minisweagent-" + uuid.uuid4().hex[:8],
                "--label",
                f"{RUN_LABEL}={run_id}",
                "--label",
                f"{ROLE_LABEL}=player:{name}",
                "--label",
                f"org.harbor.codeclash.sandbox={VERSION}",
                "--tmpfs",
                f"/{name}:rw,exec,nosuid,nodev,size=512m",
                "--tmpfs",
                "/tmp:rw,exec,nosuid,nodev,size=256m",
                "--workdir",
                f"/{name}",
                "-e",
                "HOME=/tmp",
                "-e",
                "RUSTUP_HOME=/root/.rustup",
                "--entrypoint",
                "/bin/sleep",
                image_id,
                "infinity",
            )
            .decode()
            .strip()
        )
        _container_id(SimpleNamespace(container_id=worker))
        live_workers.add(worker)
        resources.callback(release, worker)
        inspection = json.loads(docker("inspect", worker))[0]
        host = inspection["HostConfig"]
        environment = dict(entry.split("=", 1) for entry in inspection["Config"]["Env"])
        if (
            inspection["Image"] != image_id
            or host["NetworkMode"] != "none"
            or not host["ReadonlyRootfs"]
            or host["Privileged"]
            or host["CapDrop"] != ["ALL"]
            or host["Binds"]
            or host["PidMode"]
            or host["IpcMode"] not in ("", "private")
            or "no-new-privileges" not in host["SecurityOpt"]
            or host["Memory"] != 1024**3
            or host["PidsLimit"] != 256
            or any(value and credential_name(key) for key, value in environment.items())
            or any(m["Type"] != "tmpfs" for m in inspection["Mounts"])
        ):
            raise RuntimeError("BattleSnake player sandbox configuration mismatch")
        # The Docker daemon produces the archive; its contents are extracted
        # only inside this player's resource-limited sandbox, never the grader.
        docker(
            "exec",
            "-i",
            worker,
            "/bin/tar",
            "--extract",
            "--file=-",
            "--exclude=./.git",
            "--exclude=./__pycache__",
            "--no-same-owner",
            "--no-same-permissions",
            input=archive,
        )
        seats[name] = worker
        round_receipt["players"][name] = {
            "workspace_archive_sha256": hashlib.sha256(archive).hexdigest(),
            "sandbox_id": worker,
            "network": host["NetworkMode"],
            "read_only_root": host["ReadonlyRootfs"],
            "cap_drop": host["CapDrop"],
            "no_new_privileges": True,
            "host_mounts": False,
            "memory_bytes": host["Memory"],
            "pids": host["PidsLimit"],
        }
        return native_validate(
            SimpleNamespace(name=name, environment=FrozenSource(worker))
        )

    def setup(_self, players):
        # Game programs live only in their own seats. The trusted arena owns
        # the engine, log directory and its own pinned filesystem.
        if not all(p.name in seats for p in players):
            raise RuntimeError("Missing frozen BattleSnake player")
        result = arena.environment.execute(f"mkdir -p {arena.log_env}")
        if result["returncode"]:
            raise RuntimeError("Cannot prepare the BattleSnake log directory")

    def compete(_self, players):
        arena._failed_to_start_player = []
        endpoints = {player.name: 8001 + index for index, player in enumerate(players)}
        with ExitStack() as relays:
            for name, port in endpoints.items():
                worker = seats[name]
                docker(
                    "exec",
                    "-d",
                    "-e",
                    f"PORT={port}",
                    worker,
                    "/bin/sh",
                    "-c",
                    "if test -f run.sh; then exec bash run.sh; else exec python main.py; fi",
                )
                start_relay(grader, worker, port, relays)
            # Close the workers first. EOF then releases their matching
            # trusted listeners and native process ports before the next round.
            for name in endpoints:
                relays.callback(release, seats[name])
            available = set(arena._wait_for_ports(list(endpoints.values())))
            if not available:
                raise RuntimeError("All games failed to start")
            if len(available) == 1:
                missing = set(endpoints.values()) - available
                arena._failed_to_start_player.append(
                    next(n for n, p in endpoints.items() if p in missing)
                )
                return
            if len(available) < len(players):
                raise RuntimeError("Only part of the BattleSnake roster started")
            with ThreadPoolExecutor(
                max_workers=arena.game_config.get("sim_concurrency", 20)
            ) as executor:
                futures = [
                    executor.submit(arena._run_single_simulation, endpoints, i)
                    for i in range(arena.game_config["sims_per_round"])
                ]
                for future in futures:
                    future.result()

    def run_round(_self, players, round_num, **kwargs):
        nonlocal resources, round_receipt
        with ExitStack() as stack:
            resources = stack
            seats.clear()
            round_receipt = {"round": round_num, "version": VERSION, "players": {}}
            result = native_run(players, round_num, **kwargs)
        round_receipt["workers_removed"] = True
        records.append(round_receipt)
        return result

    arena.validate_code = MethodType(validate, arena)
    arena._pre_round_setup = MethodType(setup, arena)
    arena.execute_round = MethodType(compete, arena)
    arena.run_round = MethodType(run_round, arena)
