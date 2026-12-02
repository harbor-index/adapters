from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import re
import shlex
import sys
import tarfile
from pathlib import Path, PurePosixPath

from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.environments.capabilities import EnvironmentCapabilities

# The environment of the nested Harbor jobs of upstream's TerminalBench controller. Harbor's docker environment builds
# the migrated task's image and runs its container with docker compose; here the image was built with the task
# (optimization_tbench.py: the task's root filesystem, environment and working directory under
# /opt/agentswe-tbench/<task>) and its container runs in the case's slot as a container of the Editing family's
# docker replacement (agentswe_editing/docker.py): a writable layer over the image's root, a bridge network, the
# trial's bind mounts and `sleep infinity`, as Harbor's compose file runs it. The task's build context must be the one
# the image was built from (the same digest as optimization_tbench.environment_digest).
NATIVE = json.loads((Path(os.environ["AGENTSWE_HARBOR_ROOT"]) / "native.json").read_text(encoding="utf-8"))
DOCKER = [sys.executable, "-m", "agentswe_editing.docker"]
HEALTHCHECK = re.compile(r"(?mi)^HEALTHCHECK\s+(?:NONE|(?P<options>(?:--\S+\s+)*)CMD\s+(?P<command>.+))\s*$")
DURATION = re.compile(r"(\d+(?:\.\d+)?)(ms|s|m|h)")
UNITS = {"ms": 0.001, "s": 1, "m": 60, "h": 3600}


def environment_digest(directory: Path) -> str:
    """A build context by its files' paths and sha256."""
    entries = {path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
               for path in directory.rglob("*") if path.is_file()}
    digest = hashlib.sha256()
    for path in sorted(entries):
        digest.update(f"{path}\0{entries[path]}\n".encode())
    return digest.hexdigest()


def seconds(duration: str) -> float:
    """A Docker duration (1s, 1m30s, 500ms)."""
    return sum(float(value) * UNITS[unit] for value, unit in DURATION.findall(duration))


def directory_tar(source: Path) -> bytes:
    """The directory's contents, owned by root, as Harbor's tar upload sends them."""
    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w") as tar:
        for path in sorted(source.rglob("*")):
            tar.add(path, arcname=path.relative_to(source).as_posix(), recursive=False, filter=root_owned)
    return buffer.getvalue()


def root_owned(info: tarfile.TarInfo) -> tarfile.TarInfo:
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


class SandboxEnvironment(BaseEnvironment):
    @staticmethod
    def type() -> str:
        return "agentswe-sandbox"

    @property
    def capabilities(self) -> EnvironmentCapabilities:
        return EnvironmentCapabilities(mounted=True)

    @property
    def container(self) -> str:
        return re.sub(r"[^A-Za-z0-9_.-]", "-", self.session_id)

    def _validate_definition(self) -> None:
        if not (self.environment_dir / "Dockerfile").is_file():
            raise FileNotFoundError(f"{self.environment_dir / 'Dockerfile'} not found")

    async def _docker(self, arguments: list[str], stdin: bytes | None = None,
                      timeout_sec: int | None = None) -> tuple[int, bytes]:
        """A command of the docker replacement, its output with stderr merged into stdout, as Harbor runs compose."""
        process = await asyncio.create_subprocess_exec(
            *DOCKER, *arguments, stdin=asyncio.subprocess.DEVNULL if stdin is None else asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            output, _ = await asyncio.wait_for(process.communicate(stdin), timeout_sec)
        except TimeoutError:
            process.terminate()
            await process.wait()
            raise RuntimeError(f"Command timed out after {timeout_sec} seconds")
        return process.returncode, output

    async def _checked(self, arguments: list[str], stdin: bytes | None = None) -> bytes:
        code, output = await self._docker(arguments, stdin)
        if code:
            raise RuntimeError(f"docker {' '.join(arguments[:2])} failed for {self.environment_name} ({code}): "
                               f"{output.decode(errors='replace')}")
        return output

    async def start(self, force_build: bool) -> None:
        task = NATIVE["tasks"][self.environment_name]
        digest = environment_digest(self.environment_dir)
        if digest != task["digest"]:
            raise RuntimeError(f"{self.environment_name}: the task's build context ({digest}) is not the one its "
                               f"image was built from ({task['digest']})")
        arguments = ["run", "-d", "--name", self.container, "--network", "bridge"]
        for mount in self._mounts:
            if mount["type"] != "bind":
                raise ValueError(f"{self.type()} environment mounts bind mounts only: {mount}")
            arguments += ["-v", f"{mount['source']}:{mount['target']}{':ro' if mount.get('read_only') else ''}"]
        for key, value in self._startup_env().items():
            arguments += ["-e", f"{key}={value}"]
        if self._effective_cpus:
            arguments += ["--cpus", str(self._effective_cpus)]
        if self._effective_memory_mb:
            arguments += ["--memory", f"{self._effective_memory_mb}m"]
        await self._checked([*arguments, self.environment_name, "sh", "-c", "sleep infinity"])
        await self.ensure_dirs(self._mount_targets(writable_only=True))
        await self._wait_healthy()

    async def _wait_healthy(self) -> None:
        """`docker compose up --wait`: the image's health check (the Dockerfile's last HEALTHCHECK) passes."""
        checks = list(HEALTHCHECK.finditer((self.environment_dir / "Dockerfile").read_text(encoding="utf-8")))
        if not checks or checks[-1]["command"] is None:
            return
        command = checks[-1]["command"]
        if command.startswith("["):
            command = shlex.join(json.loads(command))
        options = dict(option.removeprefix("--").split("=", 1) for option in checks[-1]["options"].split())
        for _ in range(int(options.get("retries", "3"))):
            result = await self.exec(command, timeout_sec=int(seconds(options.get("timeout", "30s"))))
            if result.return_code == 0:
                return
            await asyncio.sleep(seconds(options.get("interval", "30s")))
        raise RuntimeError(f"{self.environment_name}: the container is unhealthy: {command}")

    async def stop(self, delete: bool) -> None:
        await self._checked(["rm", "-f", self.container])

    async def exec(self, command: str, cwd: str | None = None, env: dict[str, str] | None = None,
                   timeout_sec: int | None = None, user: str | int | None = None) -> ExecResult:
        arguments = ["exec"]
        if cwd := cwd or self.task_env_config.workdir:
            arguments += ["-w", cwd]
        for key, value in (self._merge_env(env) or {}).items():
            arguments += ["-e", f"{key}={value}"]
        if (user := self._resolve_user(user)) is not None:
            arguments += ["-u", str(user)]
        code, output = await self._docker([*arguments, self.container, "bash", "-c", command],
                                          timeout_sec=timeout_sec)
        return ExecResult(stdout=output.decode(errors="replace") or None, stderr=None, return_code=code)

    async def _extract(self, data: bytes, directory: str) -> None:
        quoted = shlex.quote(directory)
        await self._checked(["exec", "-i", "-u", "root", self.container, "sh", "-c",
                             f"mkdir -p {quoted} && tar -xf - -C {quoted}"], stdin=data)

    async def upload_file(self, source_path: Path | str, target_path: str) -> None:
        """As `docker cp`: into the target when it is a directory, else as the target."""
        if target_path.endswith("/") or await self.is_dir(target_path, user="root"):
            directory, name = target_path.rstrip("/") or "/", Path(source_path).name
        else:
            directory, name = PurePosixPath(target_path).parent.as_posix(), PurePosixPath(target_path).name
        buffer = io.BytesIO()
        with tarfile.open(fileobj=buffer, mode="w") as tar:
            tar.add(source_path, arcname=name, filter=root_owned)
        await self._extract(buffer.getvalue(), directory)

    async def upload_dir(self, source_dir: Path | str, target_dir: str) -> None:
        await self._extract(directory_tar(Path(source_dir)), target_dir)

    async def _archive(self, directory: str, name: str) -> tarfile.TarFile:
        data = await self._checked(["exec", "-u", "root", self.container, "tar", "-cf", "-", "-C", directory, name])
        return tarfile.open(fileobj=io.BytesIO(data))

    async def download_file(self, source_path: str, target_path: Path | str) -> None:
        """As `docker cp`: into the target when it is a directory, else as the target."""
        source = PurePosixPath(source_path)
        target = Path(target_path)
        if target.is_dir():
            target = target / source.name
        target.parent.mkdir(parents=True, exist_ok=True)
        with await self._archive(source.parent.as_posix(), source.name) as tar:
            target.write_bytes(tar.extractfile(source.name).read())

    async def download_dir(self, source_dir: str, target_dir: Path | str) -> None:
        Path(target_dir).mkdir(parents=True, exist_ok=True)
        with await self._archive(source_dir, ".") as tar:
            tar.extractall(target_dir, filter="data")
