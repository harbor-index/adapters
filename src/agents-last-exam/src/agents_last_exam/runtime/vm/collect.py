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
import shutil
import tarfile
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from tenacity import AsyncRetrying, stop_after_attempt, wait_exponential

from ..guest import script
from .cua import CuaServerClient, windows_path
from .files import SCRATCH_DIR, VmFiles, read_range, remove_scratch
from .jobs import TOOLKIT_DIR, JobRunner

# The image's Python. The image must have it anyway: scoring builds its venv from it.
DEFAULT_PYTHON = r"C:\ale-run\.venv\Scripts\python.exe"
_PACK = TOOLKIT_DIR + r"\pack.py"
_PACK_TIMEOUT_SEC = 2 * 3600
_PARALLEL = 4
_MAX_TRANSFER = 2 << 30
_MAX_EXPANDED = 4 << 30
_MAX_MEMBERS = 50_000
# A range is sized to take about _RANGE_SECONDS on this link: large ranges are
# faster on a good link (less per-request overhead), small ones survive a slow one.
_PROBE, _MIN_RANGE, _MAX_RANGE, _RANGE_SECONDS = 1 << 20, 256 << 10, 8 << 20, 15
_RETRY_WAIT = wait_exponential(multiplier=2, max=30)


def _range_from(probe_seconds: float) -> int:
    """How much to ask for per request, from how long the probe took."""
    rate = _PROBE / max(probe_seconds, 0.001)
    return max(
        _MIN_RANGE,
        min(_MAX_RANGE, int(rate * _RANGE_SECONDS) // _MIN_RANGE * _MIN_RANGE),
    )


def _sha256(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


class _Member(tarfile.TarInfo):
    """Bound extended headers before tarfile reads them into memory."""

    @classmethod
    def frombuf(cls, buf, encoding, errors):
        member = super().frombuf(buf, encoding, errors)
        if member.type == tarfile.XHDTYPE and member.size > 128 << 10:
            raise ValueError("oversized PAX header")
        if (
            member.type not in {tarfile.XHDTYPE, tarfile.REGTYPE, tarfile.DIRTYPE}
            or member.size < 0
        ):
            raise ValueError("only files and directories are allowed in an artifact")
        return member


def _unpack(archive: Path, target: Path, meta: dict) -> None:
    # A valid digest proves transmission, not that the guest archive is safe.
    # Do not expose a partial submission if any member fails validation.
    files = total = 0
    names = set()
    with tempfile.TemporaryDirectory() as staging:
        with tarfile.open(archive, "r|gz", tarinfo=_Member) as tar:
            for count, member in enumerate(tar, 1):
                parts = member.name.split("/")
                key = member.name.casefold()
                if (
                    key in names
                    or "\\" in member.name
                    or ":" in member.name
                    or any(not part or part.endswith((".", " ")) for part in parts)
                ):
                    raise ValueError(f"invalid Windows artifact path {member.name!r}")
                if (
                    not (member.isdir() or member.isfile())
                    or member.issparse()
                    or member.size < 0
                ):
                    raise ValueError(f"unsupported artifact entry {member.name!r}")
                names.add(key)
                total += member.size
                files += int(member.isfile())
                if count > _MAX_MEMBERS or total > _MAX_EXPANDED:
                    raise ValueError("archive exceeds collection limits")
                tar.extract(member, staging, set_attrs=False, filter="data")
        if (files, total) != (meta["files"], meta["bytes"]):
            raise ValueError("archive contents do not match the guest report")
        if target.is_symlink() or any(path.is_symlink() for path in target.rglob("*")):
            raise ValueError(f"link in collection target {target}")
        # Harbor may have already written its own logs into the directory.
        shutil.copytree(staging, target, dirs_exist_ok=True)


@dataclass
class _Download:
    path: Path
    size: int
    sha256: str
    step: int
    done: set[int] = field(default_factory=set)


class Collector:
    def __init__(
        self,
        client: CuaServerClient,
        files: VmFiles,
        jobs: JobRunner,
        logger: logging.Logger,
        *,
        python: str = DEFAULT_PYTHON,
    ):
        self._python = python
        self._client = client
        self._files = files
        self._jobs = jobs
        self._logger = logger
        # Archives left on the VM by a failed fetch; retry without repacking.
        self._packed: dict[str, tuple[str, dict]] = {}
        self.records: list[dict] = []
        # Neither resume state nor partial files belong in Harbor's artifact tree.
        self._pending: dict[str, _Download] = {}
        self._scratch = tempfile.TemporaryDirectory(prefix="harbor-ale-")

    def close(self) -> None:
        self._scratch.cleanup()
        self._pending.clear()

    async def install(self) -> None:
        """Put the packer on the VM. Once per VM, after the job runner."""
        await self._files.write_checked(script("pack.py").encode("utf-8"), _PACK)

    async def directory(self, source_dir: str, target_dir: Path | str) -> dict:
        began = time.monotonic()
        source, target = windows_path(source_dir), Path(target_dir)
        archive, meta = self._packed.get(source) or await self._pack(source)
        if meta["skipped"]:
            await remove_scratch(self._client, archive)
            raise RuntimeError(
                f"incomplete collection from {source}, skipped: {meta['skipped']}"
            )
        self._packed[source] = (archive, meta)
        target.parent.mkdir(parents=True, exist_ok=True)
        local = Path(self._scratch.name) / f"{uuid.uuid4().hex}.tar.gz"
        await self._fetch(archive, meta["size"], meta["sha256"], local)
        try:
            await asyncio.to_thread(_unpack, local, target, meta)
        finally:
            local.unlink(missing_ok=True)
            del self._packed[source]
            await remove_scratch(self._client, archive)
        return self._record(
            source,
            target,
            began,
            files=meta["files"],
            bytes=meta["bytes"],
            transferred_bytes=meta["size"],
            skipped=meta["skipped"],
        )

    async def file(self, source_path: str, target_path: Path | str) -> dict:
        began = time.monotonic()
        source, target = windows_path(source_path), Path(target_path)
        listed = await self._files.manifest(source)
        if listed is None or "" not in listed:
            raise FileNotFoundError(f"{source} is not a file on the VM")
        sha256, size = listed[""]
        target.parent.mkdir(parents=True, exist_ok=True)
        await self._fetch(source, size, sha256, target)
        return self._record(
            source,
            target,
            began,
            files=1,
            bytes=size,
            transferred_bytes=size,
            skipped=[],
        )

    def _record(self, source: str, target: Path, began: float, **counts) -> dict:
        record = {
            "source": source,
            "target": str(target),
            **counts,
            "seconds": round(time.monotonic() - began, 1),
        }
        self.records.append(record)
        self._logger.info(
            "collected %s: %d file(s), %d bytes, %d transferred, %.0fs",
            source,
            record["files"],
            record["bytes"],
            record["transferred_bytes"],
            record["seconds"],
        )
        return record

    async def _pack(self, source: str) -> tuple[str, dict]:
        stem = f"{SCRATCH_DIR}\\collect-{uuid.uuid4().hex}"
        archive, report = stem + ".tar.gz", stem + ".json"
        try:
            packed = await self._jobs.run(
                f'"{self._python}" "{_PACK}" --archive "{archive}" --report "{report}" --vss',
                cwd=SCRATCH_DIR,
                env={"HARBOR_PACK_SOURCE": source},
                timeout_sec=_PACK_TIMEOUT_SEC,
            )
            if packed.return_code == 3:
                raise FileNotFoundError(f"{source} does not exist on the VM")
            if packed.return_code != 0:
                raise RuntimeError(
                    f"packing {source} failed (rc={packed.return_code}): {packed.stderr or packed.stdout}"
                )
            if packed.stderr:
                self._logger.warning("packing %s: %s", source, packed.stderr.strip())
            return archive, json.loads(
                (await self._files.read_small(report)).decode("utf-8")
            )
        except BaseException:
            await remove_scratch(self._client, archive)
            raise
        finally:
            await remove_scratch(self._client, report)

    async def _retrying(self, remote: str, offset: int, length: int) -> bytes:
        """One range, tried again on its own when it fails."""
        async for attempt in AsyncRetrying(
            stop=stop_after_attempt(3), wait=_RETRY_WAIT, reraise=True
        ):
            with attempt:
                return await read_range(self._client, remote, offset, length)

    async def _range_size(self, remote: str, size: int) -> int:
        if size <= _PROBE:
            return max(size, 1)
        began = time.monotonic()
        await self._retrying(remote, 0, _PROBE)  # find out how fast this link is
        return _range_from(time.monotonic() - began)

    async def _fetch(self, remote: str, size: int, sha256: str, local: Path) -> None:
        """``remote`` to ``local``, complete and matching ``sha256``, or an error."""
        if type(size) is not int or not 0 <= size <= _MAX_TRANSFER:
            raise ValueError(
                f"invalid transfer size {size} for {remote} (limit {_MAX_TRANSFER})"
            )
        transfer = self._pending.get(remote)
        if transfer is None or (transfer.size, transfer.sha256) != (size, sha256):
            if transfer is not None:
                transfer.path.unlink(missing_ok=True)
                del self._pending[remote]
            part = Path(self._scratch.name) / f"{uuid.uuid4().hex}.part"
            transfer = _Download(
                part, size, sha256, await self._range_size(remote, size)
            )
            with part.open("xb") as handle:
                handle.truncate(size)
            self._pending[remote] = transfer
        step, done = transfer.step, transfer.done
        # Workers share a lazy iterator. next() and the seek/write pair
        # have no await points, so neither requires an asyncio lock.
        offsets = (offset for offset in range(0, size, step) if offset not in done)
        with transfer.path.open("r+b") as handle:

            async def worker() -> None:
                for offset in offsets:
                    data = await self._retrying(
                        remote, offset, min(step, size - offset)
                    )
                    handle.seek(offset)
                    handle.write(data)
                    done.add(offset)

            try:
                async with asyncio.TaskGroup() as group:
                    for _ in range(_PARALLEL):
                        group.create_task(worker())
            except ExceptionGroup as failed:
                raise failed.exceptions[0] from None

        if await asyncio.to_thread(_sha256, transfer.path) != sha256:
            del self._pending[remote]
            transfer.path.unlink()
            raise RuntimeError(f"download of {remote} failed verification")
        if local.is_dir() or local.is_symlink():
            raise ValueError(f"invalid collection file target {local}")
        await asyncio.to_thread(shutil.move, transfer.path, local)
        del self._pending[remote]
