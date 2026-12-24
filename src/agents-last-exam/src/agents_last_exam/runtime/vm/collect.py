"""Bring a directory or a file from the VM to this machine.

Nobody knows in advance how much there is to collect or how large it is, so:

* A directory is packed on the VM into one archive (``guest/pack.py``). Many
  small files then cost one transfer instead of one round trip each, logs
  compress, and a damaged transfer fails as a whole instead of dropping files.
* The archive is fetched in ranges, several at a time, each written straight
  to its place in the local file. Memory use does not grow with the file.
* A range that fails is retried on its own, and a transfer that fails keeps
  what it has: the next attempt fetches only the missing ranges.
* The result is checked against the SHA-256 computed on the VM before it is
  unpacked or moved into place.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import tarfile
import time
import uuid
from pathlib import Path

from tenacity import AsyncRetrying, stop_after_attempt, wait_exponential

from ..guest import script
from .cua import CuaServerClient, windows_path
from .files import SCRATCH_DIR, VmFiles
from .jobs import TOOLKIT_DIR, JobRunner

# The image's Python. The image must have it anyway: scoring builds its venv from it.
DEFAULT_PYTHON = r"C:\ale-run\.venv\Scripts\python.exe"
_PACK = TOOLKIT_DIR + r"\pack.py"
_PACK_TIMEOUT_SEC = 2 * 3600
_PARALLEL = 4
# A range is sized to take about _RANGE_SECONDS on this link: large ranges are
# faster on a good link (less per-request overhead), small ones survive a slow one.
_PROBE, _MIN_RANGE, _MAX_RANGE, _RANGE_SECONDS = 1 << 20, 256 << 10, 8 << 20, 15
_RETRY_WAIT = wait_exponential(multiplier=2, max=30)


def _range_from(probe_seconds: float) -> int:
    """How much to ask for per request, from how long the probe took."""
    rate = _PROBE / max(probe_seconds, 0.001)
    return max(_MIN_RANGE, min(_MAX_RANGE, int(rate * _RANGE_SECONDS) // _MIN_RANGE * _MIN_RANGE))


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _unpack(archive: Path, target: Path) -> None:
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(target, filter="data")       # no absolute paths, no links out of the target

class Collector:
    def __init__(self, client: CuaServerClient, files: VmFiles, jobs: JobRunner, logger: logging.Logger, *,
                 python: str = DEFAULT_PYTHON):
        self._python = python
        self._client, self._files, self._jobs, self._logger = client, files, jobs, logger
        self._packed: dict[str, tuple[str, dict]] = {}      # archives left on the VM by a failed fetch
        self.records: list[dict] = []                       # one entry per collected directory or file

    async def install(self) -> None:
        """Put the packer on the VM. Once per VM, after the job runner."""
        await self._files.write_checked(script("pack.py").encode("utf-8"), _PACK)

    async def directory(self, source_dir: str, target_dir: Path | str) -> dict:
        began = time.monotonic()
        source, target = windows_path(source_dir), Path(target_dir)
        archive, meta = self._packed.get(source) or await self._pack(source, vss=target.name == "output")
        self._packed[source] = (archive, meta)              # kept until it has arrived, so a retry resumes
        target.mkdir(parents=True, exist_ok=True)
        local = target.parent / f".{target.name}.collect.tar.gz"
        await self._fetch(archive, meta["size"], meta["sha256"], local)
        await asyncio.to_thread(_unpack, local, target)
        local.unlink()
        del self._packed[source]
        await self._remove(archive)
        for skipped in meta["skipped"]:
            self._logger.warning("not collected from %s: %s (%s)", source, skipped["path"], skipped["error"])
        return self._record(source, target, began, files=meta["files"], bytes=meta["bytes"],
                            transferred_bytes=meta["size"], skipped=meta["skipped"])

    async def file(self, source_path: str, target_path: Path | str) -> dict:
        began = time.monotonic()
        source, target = windows_path(source_path), Path(target_path)
        listed = await self._files.manifest(source)
        if listed is None or "" not in listed:
            raise FileNotFoundError(f"{source} is not a file on the VM")
        sha256, size = listed[""]
        target.parent.mkdir(parents=True, exist_ok=True)
        await self._fetch(source, size, sha256, target)
        return self._record(source, target, began, files=1, bytes=size, transferred_bytes=size, skipped=[])

    def _record(self, source: str, target: Path, began: float, **counts) -> dict:
        record = {"source": source, "target": str(target), **counts, "seconds": round(time.monotonic() - began, 1)}
        self.records.append(record)
        self._logger.info("collected %s: %d file(s), %d bytes, %d transferred, %.0fs", source, record["files"],
                          record["bytes"], record["transferred_bytes"], record["seconds"])
        return record

    async def _pack(self, source: str, *, vss: bool) -> tuple[str, dict]:
        stem = f"{SCRATCH_DIR}\\collect-{uuid.uuid4().hex}"
        archive, report = stem + ".tar.gz", stem + ".json"
        try:
            packed = await self._jobs.run(
                f'"{self._python}" "{_PACK}" --source "{source}" --archive "{archive}" --report "{report}"' + (" --vss" if vss else ""),
                cwd=SCRATCH_DIR, env={}, timeout_sec=_PACK_TIMEOUT_SEC)
            if packed.return_code == 3:
                raise FileNotFoundError(f"{source} does not exist on the VM")
            if packed.return_code != 0:
                raise RuntimeError(f"packing {source} failed (rc={packed.return_code}): {packed.stderr or packed.stdout}")
            if packed.stderr:
                self._logger.warning("packing %s: %s", source, packed.stderr.strip())
            return archive, json.loads((await self._files.read_small(report)).decode("utf-8"))
        except BaseException:
            await self._remove(archive)
            raise
        finally:
            await self._remove(report)

    async def _remove(self, path: str) -> None:
        try:
            await self._client.powershell(script("remove.ps1"), Path=path)
        except Exception as e:  # noqa: BLE001 - scratch files go with the VM anyway
            self._logger.debug("could not remove %s: %s", path, e)

    async def _read_range(self, remote: str, offset: int, length: int) -> bytes:
        parts, got = [], 0
        while got < length:
            raw = await self._client.read_bytes(remote, offset=offset + got, length=length - got)
            if not raw:
                raise RuntimeError(f"read_bytes {remote}@{offset + got}: empty chunk before end of file")
            parts.append(raw)
            got += len(raw)
        return b"".join(parts)

    async def _retrying(self, remote: str, offset: int, length: int) -> bytes:
        """One range, tried again on its own when it fails."""
        async for attempt in AsyncRetrying(stop=stop_after_attempt(3), wait=_RETRY_WAIT, reraise=True):
            with attempt:
                return await self._read_range(remote, offset, length)

    async def _range_size(self, remote: str, size: int) -> int:
        if size <= _PROBE:
            return max(size, 1)
        began = time.monotonic()
        await self._retrying(remote, 0, _PROBE)         # find out how fast this link is
        return _range_from(time.monotonic() - began)

    async def _fetch(self, remote: str, size: int, sha256: str, local: Path) -> None:
        """``remote`` to ``local``, complete and matching ``sha256``, or an error."""
        part = local.with_name(local.name + ".part")
        progress = local.with_name(local.name + ".part.json")
        state = json.loads(progress.read_text()) if part.exists() and progress.exists() else {}
        if (state.get("size"), state.get("sha256")) != (size, sha256):      # nothing to resume
            state = {"size": size, "sha256": sha256, "step": await self._range_size(remote, size), "done": []}
            with part.open("wb") as handle:
                handle.truncate(size)
        step, done = state["step"], set(state["done"])
        gate, writing = asyncio.Semaphore(_PARALLEL), asyncio.Lock()

        with part.open("r+b") as handle:
            async def one(offset: int) -> None:
                async with gate:
                    data = await self._retrying(remote, offset, min(step, size - offset))
                    async with writing:
                        handle.seek(offset)
                        handle.write(data)
                        done.add(offset)
                        progress.write_text(json.dumps({**state, "done": sorted(done)}))

            try:
                async with asyncio.TaskGroup() as group:    # one range failing for good stops the rest
                    for offset in range(0, size, step):
                        if offset not in done:
                            group.create_task(one(offset))
            except ExceptionGroup as failed:
                raise failed.exceptions[0] from None

        if await asyncio.to_thread(_sha256, part) != sha256:
            part.unlink()
            progress.unlink(missing_ok=True)
            raise RuntimeError(f"download of {remote} failed verification")
        part.replace(local)
        progress.unlink(missing_ok=True)
