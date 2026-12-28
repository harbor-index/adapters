"""Run a command on the VM as a detached job.

A job file is written and ``runner.ps1`` started detached; its ``done`` marker
is then polled. Long commands never ride a single HTTP request, and the command
reaches ``cmd.exe`` verbatim (harbor's Windows commands use ``%I`` loop
variables and ``>`` redirects that must not pass through a .bat).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid

from ..guest import script
from ..lifecycle import settle
from .cua import CuaServerClient, ExecResult
from .files import SCRATCH_DIR, VmFiles

TOOLKIT_DIR = r"C:\harbor\bin"
_RUNNER_PATH = TOOLKIT_DIR + r"\runner.ps1"
_POLL_MIN, _POLL_MAX = 1.0, 5.0


class JobRunner:
    def __init__(self, client: CuaServerClient, files: VmFiles, logger: logging.Logger):
        self._client, self._files, self._logger = client, files, logger

    async def install(self) -> None:
        """Put the runner on the VM. Once per VM, before the first job."""
        await self._files.mkdirs([TOOLKIT_DIR, SCRATCH_DIR])
        await self._files.write_checked(
            script("runner.ps1").encode("utf-8"), _RUNNER_PATH
        )

    async def run(
        self,
        command: str,
        *,
        cwd: str,
        env: dict[str, str],
        timeout_sec: int | None = None,
    ) -> ExecResult:
        job_dir = f"{SCRATCH_DIR}\\{uuid.uuid4().hex}"
        await self._files.mkdirs([job_dir])
        try:
            return await self._execute(job_dir, command, cwd, env, timeout_sec)
        finally:
            await settle(self._cleanup("remove.ps1", Path=job_dir))

    async def _cleanup(self, name: str, **params: str) -> None:
        """One bounded cleanup attempt. The job's failure remains primary."""
        try:
            async with asyncio.timeout(30):
                result = await self._client.powershell(script(name), **params)
            if result.return_code:
                self._logger.warning(
                    "job cleanup %s failed for %s (rc=%s)",
                    name,
                    params,
                    result.return_code,
                )
        except Exception:
            self._logger.exception("job cleanup %s failed for %s", name, params)

    async def _execute(
        self,
        job_dir: str,
        command: str,
        cwd: str,
        env: dict[str, str],
        timeout_sec: int | None,
    ) -> ExecResult:
        job = {"cmd": command, "env": env, "cwd": cwd}
        await self._client.write_bytes(
            f"{job_dir}\\job.json", json.dumps(job).encode("utf-8")
        )
        # A missing response may still mean the process started. Mark it as
        # possibly running before the launch RPC, not after the first poll.
        running = True
        try:
            launched = await self._client.powershell(
                script("launch.ps1"), JobDir=job_dir, Runner=_RUNNER_PATH
            )
            if launched.return_code != 0:
                running = False
                raise RuntimeError(
                    f"could not launch job (rc={launched.return_code}): {launched.stderr or launched.stdout}"
                )
            deadline = None if timeout_sec is None else time.monotonic() + timeout_sec
            delay = _POLL_MIN
            while not await self._client.exists(f"{job_dir}\\done", kind="file"):
                if deadline is not None and time.monotonic() >= deadline:
                    raise RuntimeError(f"Command timed out after {timeout_sec} seconds")
                await asyncio.sleep(delay)
                delay = min(delay * 1.5, _POLL_MAX)
            running = False
        finally:
            if running:
                await settle(self._cleanup("kill.ps1", JobDir=job_dir))

        result = json.loads(
            (await self._files.read_small(f"{job_dir}\\result.json")).decode(
                "utf-8-sig"
            )
        )
        if "runner_error" in result:
            raise RuntimeError(
                f"runner failed to execute the command: {result['runner_error']}"
            )
        return ExecResult(
            return_code=result["return_code"],
            stdout=result["stdout"],
            stderr=result["stderr"],
        )
