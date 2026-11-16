"""Narrow, regular-file submission transport for native CoreWar and RobotRumble.

This is a transfer boundary, not a claim of complete grading isolation. Native
validation, game execution and scoring remain authoritative. The two engines
consume a single source file; exporting an entire mutable workspace is needless.
"""

from __future__ import annotations

import hashlib
import io
import os
import re
import selectors
import shlex
import subprocess
import tarfile
import tempfile
import time
from types import MethodType, SimpleNamespace

from ..contract import valid_player_name

EXPORT_VERSION = "referee-validated-source-v2"
MAX_SOURCE_BYTES = 64 * 1024 * 1024
MAX_CONTROL_BYTES = 64
TRANSFER_TIMEOUT = 60
SUPPORTED_ARENAS = frozenset({"corewar", "robotrumble"})
RESERVED_NAMES = frozenset(
    "bin boot dev etc home lib lib32 lib64 libx32 logs lost+found media mnt opt "
    "proc root run sbin srv sys tmp usr var workspace app codeclash".split()
)


def safe_player_name(name: str) -> str:
    if not valid_player_name(name) or name in RESERVED_NAMES:
        raise ValueError("Unsafe native submission destination")
    return name


def regular_file_from_archive(data: bytes, filename: str, max_bytes: int) -> bytes:
    """Read an exact single regular member without extracting any archive path."""
    if len(data) > max_bytes + 1024 * 1024:
        raise ValueError("Submission transport exceeds its size limit")
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        members = archive.getmembers()
        if len(members) != 1:
            raise ValueError("Submission archive must contain exactly one file")
        member = members[0]
        if member.name != filename or not member.isreg() or member.issparse():
            raise ValueError("Submission must be an exact regular file, not a link")
        if member.size < 0 or member.size > max_bytes:
            raise ValueError("Submission file exceeds its size limit")
        stream = archive.extractfile(member)
        if stream is None:
            raise ValueError("Submission file is missing")
        content = stream.read(max_bytes + 1)
        if len(content) != member.size:
            raise ValueError("Submission archive has incomplete file data")
        return content


def _container_id(environment) -> str:
    value = environment.container_id
    if not isinstance(value, str) or re.fullmatch(r"[0-9a-f]{64}", value) is None:
        raise ValueError("Expected a canonical owned Docker container ID")
    return value


def copy_archive_to(container_id, path, stream, limit, timeout):
    """Stream a size- and time-bounded Docker archive without running container code."""
    with tempfile.TemporaryFile() as stderr:
        process = subprocess.Popen(
            ["docker", "cp", f"{container_id}:{path}", "-"],
            stdout=subprocess.PIPE,
            stderr=stderr,
        )
        total = 0
        deadline = time.monotonic() + timeout
        try:
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError("Submission export timed out")
                    if not selector.select(remaining):
                        raise TimeoutError("Submission export timed out")
                    chunk = os.read(
                        process.stdout.fileno(), min(65536, limit - total + 1)
                    )
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > limit:
                        raise ValueError("Docker archive exceeds its size limit")
                    stream.write(chunk)
            returncode = process.wait(timeout=max(0.01, deadline - time.monotonic()))
            if returncode:
                stderr.seek(0)
                detail = stderr.read(2000).decode(errors="replace")
                if f"Could not find the file {path} in container" in detail:
                    raise FileNotFoundError(path)
                raise RuntimeError(f"Docker submission export failed: {detail}")
        finally:
            if process.poll() is None:
                process.kill()
            process.wait()
            process.stdout.close()


def _copy_archive(container_id: str, filename: str, max_bytes: int) -> bytes:
    stream = io.BytesIO()
    copy_archive_to(
        container_id,
        f"/workspace/{filename}",
        stream,
        max_bytes + 1024 * 1024,
        TRANSFER_TIMEOUT,
    )
    return stream.getvalue()


def read_regular_file(environment, filename: str, max_bytes=MAX_SOURCE_BYTES) -> bytes:
    if filename not in {"warrior.red", "robot.py", "robot.js", ".codeclash_exec"}:
        raise ValueError("Unexpected native submission filename")
    data = _copy_archive(_container_id(environment), filename, max_bytes)
    return regular_file_from_archive(data, filename, max_bytes)


def robot_entrypoint(data: bytes) -> str:
    # Native validation selects js before py and writes this exact basename.
    try:
        value = data.decode("ascii").strip()
    except UnicodeDecodeError as exc:
        raise ValueError("Invalid native RobotRumble entrypoint") from exc
    if value not in {"robot.js", "robot.py"}:
        raise ValueError("Invalid native RobotRumble entrypoint")
    return value


def _destination_archive(name: str, filename: str, content: bytes) -> bytes:
    """Create trusted metadata; never carry host UID/GID or source tar headers."""
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode="w") as archive:
        directory = tarfile.TarInfo(name)
        directory.type = tarfile.DIRTYPE
        directory.mode = 0o755
        archive.addfile(directory)
        source = tarfile.TarInfo(f"{name}/{filename}")
        source.mode = 0o644
        source.size = len(content)
        archive.addfile(source, io.BytesIO(content))
    return stream.getvalue()


def _checked(environment, command: str) -> None:
    result = environment.execute(command)
    if result.get("returncode") != 0:
        raise RuntimeError(f"Submission staging failed: {result.get('output', '')}")


class _FrozenEnvironment:
    """Freeze only the native control-file read; leave all other behavior alone."""

    def __init__(self, environment, entrypoint):
        self._environment = environment
        self._entrypoint = entrypoint

    def __getattr__(self, name):
        return getattr(self._environment, name)

    def execute(self, action, *args, **kwargs):
        if action == "cat .codeclash_exec":
            return {"returncode": 0, "output": self._entrypoint + "\n"}
        return self._environment.execute(action, *args, **kwargs)


class _PlayerView:
    def __init__(self, player, entrypoint):
        self._player = player
        self.environment = _FrozenEnvironment(player.environment, entrypoint)

    def __getattr__(self, name):
        return getattr(self._player, name)


class _CoreWarValidationEnvironment:
    """Run the pinned native validator against the single file in the referee."""

    def __init__(self, referee, name):
        self.referee = referee
        self.directory = f"/{safe_player_name(name)}"

    def execute(self, action, **kwargs):
        if action.startswith("./src/pmars "):
            action = "/workspace/" + action.removeprefix("./")
        elif action != "ls":
            raise RuntimeError("Unexpected command from the pinned CoreWar validator")
        return self.referee.execute(action, cwd=self.directory, **kwargs)


def install_safe_submission_export(arena, arena_id: str, records: list) -> bool:
    """Install on one arena instance before running its native tournament.

    Receipts belong in a separate submission-exports.json artifact. The hook
    preserves source bytes and native entrypoints, rejects nonregular sources
    and exports at most 64 MiB per source. It never imports submitted modules.
    """
    if arena_id not in SUPPORTED_ARENAS:
        return False
    if getattr(arena, "_harbor_regular_source_export", False):
        raise ValueError("Safe submission export already installed")
    original_execute = arena.execute_round
    frozen = {}
    staged_destinations = set()
    validated_sources = {}

    def check_destination(name):
        if name not in staged_destinations:
            _checked(arena.environment, f"test ! -e /{name} && test ! -L /{name}")

    def stage(name, filename, content):
        _checked(arena.environment, f"rm -rf -- /{name}")
        subprocess.run(
            ["docker", "cp", "-", f"{_container_id(arena.environment)}:/"],
            input=_destination_archive(name, filename, content),
            check=True,
            capture_output=True,
            timeout=TRANSFER_TIMEOUT,
        )
        staged_destinations.add(name)
        return {
            "player": name,
            "entrypoint": filename,
            "bytes": len(content),
            "sha256": hashlib.sha256(content).hexdigest(),
        }

    native_validate = arena.validate_code

    def validate_submission(_self, player):
        name = safe_player_name(player.name)
        validated_sources.pop(name, None)
        check_destination(name)
        if arena_id == "corewar":
            try:
                content = read_regular_file(player.environment, "warrior.red")
            except FileNotFoundError:
                return False, "There should be a `warrior.red` file"
            entry = stage(name, "warrior.red", content)
            view = _CoreWarValidationEnvironment(arena.environment, name)
            verdict = native_validate(SimpleNamespace(name=name, environment=view))
        else:
            from .robot_validation import validate_frozen_robot

            def read_source(filename):
                try:
                    return read_regular_file(player.environment, filename)
                except FileNotFoundError:
                    return None

            def selected(filename):
                player.environment.execute(f'echo "{filename}" > .codeclash_exec')

            verdict, source = validate_frozen_robot(
                arena.environment, native_validate, read_source, on_select=selected
            )
            if verdict[0]:
                entry = stage(name, *source)
        if verdict[0]:
            validated_sources[name] = entry
        return verdict

    arena.validate_code = MethodType(validate_submission, arena)

    def pre_round_setup(_self, agents):
        frozen.clear()
        names = [safe_player_name(player.name) for player in agents]
        if len(set(names)) != len(names):
            raise ValueError("Duplicate native player destinations")
        _container_id(arena.environment)
        for name in names:
            check_destination(name)
        receipt = {
            "schema_version": 1,
            "export_version": EXPORT_VERSION,
            "arena": arena_id,
            "competition_sequence": len(records),
            "max_source_bytes": MAX_SOURCE_BYTES,
            "players": [],
        }
        if any(name not in validated_sources for name in names):
            raise RuntimeError("Native round requires referee-validated submissions")
        for name in names:
            entry = validated_sources.pop(name)
            receipt["players"].append(entry)
            frozen[name] = entry["entrypoint"]
        _checked(arena.environment, f"mkdir -p {shlex.quote(str(arena.log_env))}")
        records.append(receipt)

    def execute_round(_self, agents):
        if arena_id == "robotrumble":
            if set(frozen) != {player.name for player in agents}:
                raise RuntimeError("Missing frozen native RobotRumble entrypoints")
            views = [_PlayerView(player, frozen[player.name]) for player in agents]
            return original_execute(views)
        return original_execute(agents)

    arena._pre_round_setup = MethodType(pre_round_setup, arena)
    arena.execute_round = MethodType(execute_round, arena)
    arena._harbor_regular_source_export = True
    return True
