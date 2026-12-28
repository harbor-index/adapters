"""Harbor environment for one fresh ALE Windows VM per execution phase.

This module orders the work. Getting and returning the VM is left to the
provider in ``cloud``; everything done on the running VM to ``vm``.

The image's guest must already run ALE's cua-server. ``environment/setup.bat``,
if present, runs once after the VM is up; a non-zero exit fails ``start``.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import time
from contextlib import AsyncExitStack
from ipaddress import ip_address, ip_network
from pathlib import Path, PureWindowsPath

from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.environments.capabilities import EnvironmentCapabilities
from harbor.models.task.config import TaskOS
from harbor.models.trial.paths import EnvironmentPaths

from ..cloud import build_provider
from ..cloud.base import Vm, VmProvider, VmSpec, release_with_retry
from ..config import reject_unknown, settings
from ..lifecycle import settle
from ..vm import cua
from ..vm.collect import DEFAULT_PYTHON, Collector
from ..vm.egress import check_outbound
from ..vm.files import VmFiles
from ..vm.jobs import JobRunner

_PROBE_TIMEOUT = 10.0
_CLOSE_TIMEOUT = 15.0
_RECOLLECT_TIMEOUT = 300.0
_PRIVATE_NETWORKS = tuple(
    ip_network(net)
    for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)


def _cua_endpoint(address: str, port: int) -> str:
    """Connect only to a private literal or a local tunnel, never a public CUA."""
    if not isinstance(address, str) or "%" in address:
        raise ValueError("CUA requires a private or loopback IP literal")
    try:
        ip = ip_address(address)
    except ValueError as exc:
        raise ValueError("CUA requires a private or loopback IP literal") from exc
    if not ip.is_loopback and not any(ip in network for network in _PRIVATE_NETWORKS):
        raise ValueError("CUA requires a private or loopback IP; use a trusted tunnel")
    host = f"[{ip}]" if ip.version == 6 else str(ip)
    return f"http://{host}:{port}"


def _result(result: cua.ExecResult | None) -> ExecResult | None:
    if result is None:
        return None
    return ExecResult(
        stdout=result.stdout, stderr=result.stderr, return_code=result.return_code
    )


class WindowsVmEnvironment(BaseEnvironment):
    """``environment.import_path: agents_last_exam.runtime.environments:WindowsVmEnvironment``.

    ``kwargs.provider`` names who provides the VM and ``kwargs.provider_params``
    is what that provider needs (see ``cloud.build_provider``); ``kwargs.cua``
    says how the VM's cua-server is reached. Set ``guest_python`` if the VM's
    Python executable for preflight, grading and collection is not at the default ALE path.
    """

    def __init__(
        self,
        *args,
        provider: str | None = None,
        provider_params: dict | None = None,
        cua: dict | None = None,
        guest_python: str = DEFAULT_PYTHON,
        **kwargs,
    ):
        reject_unknown(
            "environment.kwargs",
            kwargs,
            inspect.signature(BaseEnvironment.__init__).parameters,
        )
        if not isinstance(guest_python, str):
            raise TypeError("guest_python must be a Windows executable path")
        executable = PureWindowsPath(guest_python)
        local_exe = (
            executable.is_absolute()
            and len(executable.drive) == 2
            and guest_python.lower().endswith(".exe")
        )
        if (
            not local_exe and guest_python.lower() not in {"python", "python.exe"}
        ) or any(ch in guest_python for ch in '"%!\r\n\0'):
            raise ValueError(
                "guest_python must be python[.exe] or an absolute Windows .exe path without arguments"
            )
        self.guest_python = guest_python
        self._provider: VmProvider = build_provider(provider, provider_params)
        reach = settings("cua", cua, optional={"port": 5000, "ready_timeout_sec": 900})
        self._cua_port, self._cua_ready_timeout_sec = (
            int(reach["port"]),
            int(reach["ready_timeout_sec"]),
        )
        if not 1 <= self._cua_port <= 65535 or self._cua_ready_timeout_sec <= 0:
            raise ValueError(
                "cua.port must be 1-65535 and ready_timeout_sec must be positive"
            )
        self._vm: Vm | None = None
        self._client: cua.CuaServerClient | None = None
        self._files: VmFiles | None = None
        self._jobs: JobRunner | None = None
        self._collector: Collector | None = None
        self._not_collected: dict[
            tuple[str, str, str], str
        ] = {}  # (kind, source, target) -> why
        super().__init__(*args, **kwargs)
        self._provider.logger = self.logger

    @staticmethod
    def type() -> str:
        return "ale-windows-vm"

    @property
    def capabilities(self) -> EnvironmentCapabilities:
        return EnvironmentCapabilities(windows=True, mounted=False)

    def _spec(self) -> VmSpec:
        cfg = self.task_env_config
        return VmSpec(
            name=self.session_id,
            image=cfg.docker_image or "",
            storage_mb=cfg.storage_mb or 0,
            cpus=cfg.cpus,
            memory_mb=cfg.memory_mb,
        )

    def _validate_definition(self):
        cfg = self.task_env_config
        if cfg.os != TaskOS.WINDOWS:
            raise ValueError(
                f"{self.type()} runs Windows VMs only; set [environment].os = 'windows'."
            )
        if not cfg.workdir:
            raise ValueError(
                "[environment].workdir is required (e.g. 'C:/harbor/work')."
            )
        if getattr(self._provider, "access", None) == "public":
            raise ValueError("CUA requires private access; use a trusted tunnel")
        self._provider.validate(self._spec())

    def _started(self) -> tuple[VmFiles, JobRunner]:
        if self._files is None or self._jobs is None:
            raise RuntimeError("environment not started")
        return self._files, self._jobs

    # ------------------------------------------------------------------ lifecycle

    async def _acquire(self) -> None:
        # Assign inside the protected task so a late VM is visible to rollback.
        # Bound out-of-tree providers too: acquire must roll back on timeout.
        async with asyncio.timeout(self.task_env_config.build_timeout_sec):
            self._vm = await self._provider.acquire(self._spec())

    async def start(self, force_build: bool) -> None:
        if self._vm is not None:
            if self._client is None:
                raise RuntimeError(
                    f"VM {self._vm.id} is pending deletion; retry stop(delete=True)"
                )
            return
        began = time.monotonic()
        try:
            await settle(self._acquire())
            endpoint = _cua_endpoint(self._vm.address, self._cua_port)
            await self._wait_for_cua(endpoint)
            client = self._client = cua.CuaServerClient(endpoint)
            if self._provider.outbound_check:
                await check_outbound(client, self._provider.outbound_check)
            self._files = VmFiles(client)
            self._jobs = JobRunner(client, self._files, self.logger)
            await self._jobs.install()
            self._collector = Collector(
                client, self._files, self._jobs, self.logger, python=self.guest_python
            )
            await self._collector.install()
            paths = EnvironmentPaths.for_os(self.os)
            await self._files.mkdirs(
                [
                    paths.agent_dir,
                    paths.verifier_dir,
                    paths.artifacts_dir,
                    paths.tests_dir,
                    paths.solution_dir,
                    paths.default_skills_dir,
                    self.task_env_config.workdir,
                ]
            )
            # This provider boots a VM, never a Docker build. Harbor's default
            # helper skips uploads when a CLI replay Dockerfile is present.
            if self._enable_environment_dir_upload and self.environment_dir.is_dir():
                await self.upload_dir(
                    self.environment_dir, self.task_env_config.workdir
                )
            if (self.environment_dir / "setup.bat").is_file():
                result = await self.exec("setup.bat")
                if result.return_code != 0:
                    raise RuntimeError(
                        f"environment/setup.bat exited {result.return_code}\n"
                        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                    )
        except BaseException as error:
            await self._cleanup(delete=True, cause=error)
            raise
        self.logger.info("environment ready in %.0fs", time.monotonic() - began)

    async def _wait_for_cua(self, endpoint: str) -> None:
        # Single short attempts: the default client retries a dead endpoint
        # for minutes per call, while a booting guest needs fast re-polls.
        probe = cua.CuaServerClient(endpoint, rpc_timeout=_PROBE_TIMEOUT, attempts=1)
        try:
            deadline = time.monotonic() + self._cua_ready_timeout_sec
            last: Exception | None = None
            while time.monotonic() < deadline:
                try:
                    result = await probe.run_command("cmd /c echo ok", timeout_sec=10)
                    if result.return_code == 0:
                        return
                    last = RuntimeError(
                        f"probe exited {result.return_code}: {result.stderr}"
                    )
                except RuntimeError as e:
                    last = e
                    # A guest that shuts itself down never answers; stop waiting.
                    state = await self._provider.state(self._vm.id)
                    if state != "RUNNING":
                        raise RuntimeError(
                            f"vm_not_running: {self._vm.id} went {state} before cua-server answered: {last}"
                        ) from e
                await asyncio.sleep(5)
        finally:
            try:
                async with asyncio.timeout(_CLOSE_TIMEOUT):
                    await probe.close()
            except Exception:
                self.logger.exception("failed to close readiness probe")
        # Not TimeoutError: harbor reports any TimeoutError from start() as its
        # own build timeout, which would hide this cause.
        raise RuntimeError(
            f"runtime_healthcheck_timeout: cua-server at {endpoint} not ready "
            f"within {self._cua_ready_timeout_sec}s: {last}"
        )

    async def stop(self, delete: bool) -> None:
        await self._cleanup(delete)

    async def _cleanup(self, delete: bool, cause: BaseException | None = None) -> None:
        try:
            await settle(self._shutdown(delete), propagate_cancel=cause is None)
        except (Exception, asyncio.CancelledError) as error:
            if cause is None:
                raise
            cause.add_note(f"VM cleanup failed: {error}")
            self.logger.exception(
                "VM cleanup failed while handling %s", type(cause).__name__
            )

    async def _shutdown(self, delete: bool) -> None:
        collector, self._collector = self._collector, None
        self._files = self._jobs = None
        self._not_collected.clear()  # Final snapshot remains in collection.json.
        client, self._client = self._client, None
        # Register in reverse order. In particular neither local scratch
        # cleanup nor a failed CUA close can suppress VM release.
        async with AsyncExitStack() as cleanup:
            if self._vm is not None:
                cleanup.push_async_callback(self._release, self._vm, delete)
            if client is not None:
                cleanup.push_async_callback(self._close_client, client)
            if collector is not None:
                cleanup.callback(collector.close)

    @staticmethod
    async def _close_client(client: cua.CuaServerClient) -> None:
        async with asyncio.timeout(_CLOSE_TIMEOUT):
            await client.close()

    async def _release(self, vm: Vm, delete: bool) -> None:
        if delete:
            await release_with_retry(self._provider, vm.id)
            self.logger.info("%s %s deleted", self._provider.label, vm.id)
        else:
            self.logger.warning(
                "%s %s left RUNNING and billing at %s; delete it with `%s`",
                self._provider.label,
                vm.id,
                vm.address,
                self._provider.manual_delete_hint(vm.id),
            )
        # Retain the handle for another stop() if release failed.
        self._vm = None

    # ------------------------------------------------------------------ what harbor calls on a running VM

    async def _require_submission(self, source: str) -> None:
        """Harbor collects artifacts best-effort; never score a failed transfer."""
        manifest = self.trial_paths.artifacts_manifest_path
        entries = json.loads(manifest.read_text(encoding="utf-8"))
        entry = next(
            (
                item
                for item in reversed(entries)
                if item["source"] == source and item.get("service") in (None, "main")
            ),
            None,
        )
        if not entry or entry["status"] != "ok" or entry["type"] != "directory":
            raise RuntimeError(f"No complete artifact transfer for {source}")
        if not await self.is_dir(source):
            raise RuntimeError(f"Artifact not staged on verifier: {source}")

    async def exec(
        self,
        command: str,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_sec: int | None = None,
        user: str | int | None = None,
    ) -> ExecResult:
        if self._resolve_user(user) is not None:
            raise NotImplementedError(
                f"{self.type()} runs every command as the desktop user; `user` is not supported"
            )
        _, jobs = self._started()
        # Environment names in Windows are case-insensitive. Never let a scoped
        # agent override change the interpreter used by healthchecks and grading.
        merged = {
            key: value
            for key, value in (self._merge_env(env) or {}).items()
            if key.upper() != "HARBOR_GUEST_PYTHON"
        }
        if required := merged.pop("ALE_REQUIRED_ARTIFACT", None):
            await self._require_submission(required)
        merged["HARBOR_GUEST_PYTHON"] = self.guest_python
        return _result(
            await jobs.run(
                command,
                cwd=cua.windows_path(cwd or self.task_env_config.workdir),
                env=merged,
                timeout_sec=timeout_sec,
            )
        )

    # chmod has no meaning here (Windows ACLs); the parameter is accepted and ignored.
    async def ensure_dirs(self, dirs, *, chmod: bool = True) -> ExecResult | None:
        return _result(await self._started()[0].ensure_dirs(dirs))

    async def empty_dirs(self, dirs, *, chmod: bool = True) -> ExecResult | None:
        # ArtifactHandler does not inspect the return code. A failed cleanup
        # could otherwise let a stale board replace a genuine empty submission.
        result = await self._started()[0].empty_dirs(dirs)
        if result and result.return_code:
            raise RuntimeError(
                f"Could not empty guest directories (rc={result.return_code})"
            )
        return _result(result)

    async def reset_dirs(
        self, *, remove_dirs, create_dirs, chmod_dirs=None
    ) -> ExecResult:
        return _result(await self._started()[0].reset_dirs(remove_dirs, create_dirs))

    # Existence probes read the filesystem directly; the user they run as is
    # irrelevant (harbor's artifact collection asks with user="root").
    async def is_dir(self, path: str, user: str | int | None = None) -> bool:
        return await self._started()[0].is_dir(path)

    async def is_file(self, path: str, user: str | int | None = None) -> bool:
        return await self._started()[0].is_file(path)

    async def upload_file(self, source_path: Path | str, target_path: str):
        await self._started()[0].upload_file(source_path, target_path)

    async def upload_dir(self, source_dir: Path | str, target_dir: str):
        await self._started()[0].upload_dir(source_dir, target_dir)

    async def download_file(self, source_path: str, target_path: Path | str):
        await self._collect("file", source_path, str(target_path))

    async def download_dir(self, source_dir: str, target_dir: Path | str):
        await self._collect("directory", source_dir, str(target_dir))

    async def _collect(self, kind: str, source: str, target: str) -> None:
        if self._collector is None:
            raise RuntimeError("environment not started")
        key = (kind, source, target)
        transfer = (
            self._collector.directory if kind == "directory" else self._collector.file
        )
        try:
            # Harbor records failure as soon as download_* raises. Retry here,
            # not in stop(), so its manifest describes what will be graded.
            try:
                await transfer(source, target)
            except (RuntimeError, TimeoutError) as error:
                self.logger.warning("Retrying collection of %s: %s", source, error)
                async with asyncio.timeout(_RECOLLECT_TIMEOUT):
                    await transfer(source, target)
        except FileNotFoundError:
            raise  # nothing there; harbor asks for paths a task may not have produced
        except Exception as e:
            self._not_collected[key] = f"{type(e).__name__}: {e}"
            raise
        else:
            self._not_collected.pop(key, None)
        finally:
            self._write_collection_record()

    def _write_collection_record(self) -> None:
        """collection.json in the trial directory: what came back from the VM and what did not."""
        # The agent and a separate verifier share a trial directory. Replace
        # this session's snapshot, not the other environment's evidence.
        path = self.trial_paths.trial_dir / "collection.json"
        previous = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        record = {}
        pending_files = [
            {"kind": kind, "source": source, "target": target, "error": error}
            for (kind, source, target), error in self._not_collected.items()
        ]
        for key, rows in (
            ("collected", self._collector.records),
            ("not_collected", pending_files),
        ):
            record[key] = [
                row
                for row in previous.get(key, [])
                if row.get("session_id") != self.session_id
            ]
            record[key].extend({**row, "session_id": self.session_id} for row in rows)
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(".pending")
        pending.write_text(
            json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
        pending.replace(path)
