"""The harbor environment: one prepared ALE Windows VM per trial.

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
from pathlib import Path

from harbor.environments.base import BaseEnvironment, ExecResult
from harbor.environments.capabilities import EnvironmentCapabilities
from harbor.models.task.config import TaskOS
from harbor.models.trial.paths import EnvironmentPaths

from ..cloud import build_provider
from ..cloud.base import Vm, VmProvider, VmSpec, release_with_retry
from ..config import reject_unknown, settings
from ..vm import cua
from ..vm.collect import DEFAULT_PYTHON, Collector
from ..vm.egress import check_outbound
from ..vm.files import VmFiles
from ..vm.jobs import JobRunner

_PROBE_TIMEOUT = 10.0


def _result(result: cua.ExecResult | None) -> ExecResult | None:
    if result is None:
        return None
    return ExecResult(stdout=result.stdout, stderr=result.stderr, return_code=result.return_code)


class WindowsVmEnvironment(BaseEnvironment):
    """``environment.import_path: agents_last_exam.runtime.environments:WindowsVmEnvironment``.

    ``kwargs.provider`` names who provides the VM and ``kwargs.provider_params``
    is what that provider needs (see ``cloud.build_provider``); ``kwargs.cua``
    says how the VM's cua-server is reached. Set ``guest_python`` if the VM's
    Python executable for output collection is not at the default ALE path.
    """

    def __init__(self, *args, provider: str | None = None, provider_params: dict | None = None,
                 cua: dict | None = None, guest_python: str = DEFAULT_PYTHON, **kwargs):
        reject_unknown("environment.kwargs", kwargs, inspect.signature(BaseEnvironment.__init__).parameters)
        if not isinstance(guest_python, str) or not guest_python.strip() or any(
            char in guest_python for char in '"%\r\n\0'
        ):
            raise ValueError("guest_python must name a Windows Python executable without arguments")
        self.guest_python = guest_python
        self._provider: VmProvider = build_provider(provider, provider_params)
        reach = settings("cua", cua, optional={"port": 5000, "ready_timeout_sec": 900})
        self._cua_port, self._cua_ready_timeout_sec = int(reach["port"]), int(reach["ready_timeout_sec"])
        self._vm: Vm | None = None
        self._client: cua.CuaServerClient | None = None
        self._files: VmFiles | None = None
        self._jobs: JobRunner | None = None
        self._collector: Collector | None = None
        self._not_collected: dict[tuple[str, str, str], str] = {}    # (kind, source, target) -> why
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
        return VmSpec(name=self.session_id, image=cfg.docker_image or "", storage_mb=cfg.storage_mb or 0,
                      cpus=cfg.cpus, memory_mb=cfg.memory_mb)

    def _validate_definition(self):
        cfg = self.task_env_config
        if cfg.os != TaskOS.WINDOWS:
            raise ValueError(f"{self.type()} runs Windows VMs only; set [environment].os = 'windows'.")
        if not cfg.workdir:
            raise ValueError("[environment].workdir is required (e.g. 'C:/harbor/work').")
        self._provider.validate(self._spec())

    def _started(self) -> tuple[VmFiles, JobRunner]:
        if self._files is None or self._jobs is None:
            raise RuntimeError("environment not started")
        return self._files, self._jobs

    # ------------------------------------------------------------------ lifecycle

    async def start(self, force_build: bool) -> None:
        if self._vm is not None:
            return
        began = time.monotonic()
        # Creating the VM can outlive a cancellation (a thread or a CLI call
        # keeps going). If the trial is cancelled meanwhile, wait for it and
        # delete whatever it created rather than leave a billing VM.
        acquire = asyncio.ensure_future(self._provider.acquire(self._spec()))
        try:
            self._vm = await asyncio.shield(acquire)
        except asyncio.CancelledError:
            try:
                self._vm = await acquire
            except Exception:  # noqa: BLE001 - acquire already deleted it
                pass
            await self._delete_vm()
            raise
        try:
            endpoint = f"http://{self._vm.address}:{self._cua_port}"
            await self._wait_for_cua(endpoint)
            client = self._client = cua.CuaServerClient(endpoint)
            if self._provider.outbound_check:
                await check_outbound(client, self._provider.outbound_check)
            self._files = VmFiles(client)
            self._jobs = JobRunner(client, self._files, self.logger)
            await self._jobs.install()
            self._collector = Collector(client, self._files, self._jobs, self.logger, python=self.guest_python)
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
            await self._upload_environment_dir_after_start()
            if (self.environment_dir / "setup.bat").is_file():
                result = await self.exec("setup.bat")
                if result.return_code != 0:
                    raise RuntimeError(
                        f"environment/setup.bat exited {result.return_code}\n"
                        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
                    )
        except BaseException:
            if self._client is not None:
                await self._client.close()
                self._client = None
            try:
                await asyncio.shield(self._delete_vm())
            except Exception as e:  # noqa: BLE001 - keep the start failure as the raised error
                self.logger.error("%s", e)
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
                    last = RuntimeError(f"probe exited {result.return_code}: {result.stderr}")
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
            await probe.close()
        # Not TimeoutError: harbor reports any TimeoutError from start() as its
        # own build timeout, which would hide this cause.
        raise RuntimeError(
            f"runtime_healthcheck_timeout: cua-server at {endpoint} not ready "
            f"within {self._cua_ready_timeout_sec}s: {last}"
        )

    async def stop(self, delete: bool):
        # harbor carries on after a download that failed. Whatever is still
        # missing gets one more try here, the last moment the VM exists.
        for kind, source, target in list(self._not_collected):
            try:
                await self._collect(kind, source, target)
            except Exception as e:  # noqa: BLE001 - recorded in collection.json; the trial goes on
                self.logger.error("could not collect %s from the VM: %s", source, e)
        self._files = self._jobs = self._collector = None
        if self._client is not None:
            await self._client.close()
            self._client = None
        if self._vm is None:
            return
        if delete:
            await self._delete_vm()
        else:
            self.logger.warning(
                "%s %s left RUNNING and billing at %s; delete it with `%s`",
                self._provider.label, self._vm.id, self._vm.address, self._provider.manual_delete_hint(self._vm.id),
            )
            self._vm = None

    async def _delete_vm(self) -> None:
        vm, self._vm = self._vm, None
        if vm is None:
            return
        await release_with_retry(self._provider, vm.id)
        self.logger.info("%s %s deleted", self._provider.label, vm.id)

    # ------------------------------------------------------------------ what harbor calls on a running VM

    async def exec(
        self,
        command: str,
        cwd: str | None = None,
        env: dict[str, str] | None = None,
        timeout_sec: int | None = None,
        user: str | int | None = None,
    ) -> ExecResult:
        if self._resolve_user(user) is not None:
            raise NotImplementedError(f"{self.type()} runs every command as the desktop user; `user` is not supported")
        _, jobs = self._started()
        return _result(await jobs.run(command, cwd=cua.windows_path(cwd or self.task_env_config.workdir),
                                      env=self._merge_env(env) or {}, timeout_sec=timeout_sec))

    # chmod has no meaning here (Windows ACLs); the parameter is accepted and ignored.
    async def ensure_dirs(self, dirs, *, chmod: bool = True) -> ExecResult | None:
        return _result(await self._started()[0].ensure_dirs(dirs))

    async def empty_dirs(self, dirs, *, chmod: bool = True) -> ExecResult | None:
        return _result(await self._started()[0].empty_dirs(dirs))

    async def reset_dirs(self, *, remove_dirs, create_dirs, chmod_dirs=None) -> ExecResult:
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
        try:
            await (self._collector.directory if kind == "directory" else self._collector.file)(source, target)
        except FileNotFoundError:
            raise                       # nothing there; harbor asks for paths a task may not have produced
        except Exception as e:
            self._not_collected[key] = f"{type(e).__name__}: {e}"
            raise
        else:
            self._not_collected.pop(key, None)
        finally:
            self._write_collection_record()

    def _write_collection_record(self) -> None:
        """collection.json in the trial directory: what came back from the VM and what did not."""
        record = {"collected": self._collector.records,
                  "not_collected": [{"kind": kind, "source": source, "target": target, "error": error}
                                    for (kind, source, target), error in self._not_collected.items()]}
        path = self.trial_paths.trial_dir / "collection.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_suffix(".pending")
        pending.write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        pending.replace(path)
