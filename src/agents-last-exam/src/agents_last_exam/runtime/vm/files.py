"""Files on the VM: directories, uploads checked against an in-VM SHA-256
manifest, and small reads. Bringing results back is ``collect``."""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import logging
import uuid
from pathlib import Path, PureWindowsPath
from typing import BinaryIO

from ..guest import script
from .cua import CHUNK_SIZE, CuaServerClient, ExecResult, windows_path

SCRATCH_DIR = r"C:\harbor\jobs"
_READ_CONCURRENCY = 8
_MAX_SMALL_READ = 16 << 20  # Manifests, pack reports and command results only.


async def read_range(
    client: CuaServerClient, path: str, offset: int, length: int
) -> bytes:
    """CUA may return a short read; never accept gaps or excess data."""
    data = bytearray()
    while len(data) < length:
        start = offset + len(data)
        chunk = await client.read_bytes(path, offset=start, length=length - len(data))
        if not chunk or len(data) + len(chunk) > length:
            raise RuntimeError(
                f"read_bytes {path}@{start}: invalid chunk size {len(chunk)}"
            )
        data.extend(chunk)
    return bytes(data)


async def remove_scratch(client: CuaServerClient, path: str) -> None:
    """Scratch files disappear with the VM; cleanup must not hide the original error."""
    try:
        result = await client.powershell(script("remove.ps1"), Path=path)
        if result.return_code:
            logging.getLogger(__name__).warning(
                "Could not clean up %s: %s", path, result.stderr
            )
    except Exception:
        logging.getLogger(__name__).warning(
            "Could not clean up %s", path, exc_info=True
        )


class VmFiles:
    def __init__(self, client: CuaServerClient):
        self._client = client

    # ------------------------------------------------------------------ directories

    async def _dirs(self, operation: str, dirs) -> ExecResult:
        paths = [windows_path(d) for d in dirs]
        if not paths:
            return ExecResult(0)
        command = script("directories.ps1")
        # JobRunner creates the toolkit and scratch directories before we
        # can upload a file. Also keep one-off job creation a single RPC.
        if (
            operation == "create"
            and len(paths) <= 2
            and all(p.isascii() and len(p) <= 260 for p in paths)
        ):
            return await self._client.powershell(
                command, Operation=operation, Dirs=paths
            )

        # CUA chunks write_bytes. Neither the number of directories nor their
        # names can grow the command line or change PowerShell syntax.
        data = json.dumps(paths, ensure_ascii=False).encode("utf-8")
        target = rf"{SCRATCH_DIR}\dirs-{uuid.uuid4().hex}.json"
        try:
            await self._client.write_bytes(target, data)
            return await self._client.powershell(
                command,
                Operation=operation,
                ListPath=target,
                Digest=hashlib.sha256(data).hexdigest(),
            )
        finally:
            await remove_scratch(self._client, target)

    async def mkdirs(self, dirs) -> None:
        result = await self._dirs("create", dirs)
        if result.return_code != 0:
            raise RuntimeError(
                f"mkdir failed (rc={result.return_code}): {result.stderr or result.stdout}"
            )

    async def ensure_dirs(self, dirs) -> ExecResult | None:
        return await self._dirs("create", dirs) if dirs else None

    async def empty_dirs(self, dirs) -> ExecResult | None:
        return await self._dirs("empty", dirs) if dirs else None

    async def reset_dirs(self, remove_dirs, create_dirs) -> ExecResult:
        result = (
            await self._dirs("remove", remove_dirs) if remove_dirs else ExecResult(0)
        )
        if result.return_code != 0 or not create_dirs:
            return result
        return await self._dirs("create", create_dirs)

    async def is_dir(self, path: str) -> bool:
        return await self._client.exists(windows_path(path), kind="directory")

    async def is_file(self, path: str) -> bool:
        return await self._client.exists(windows_path(path), kind="file")

    # ------------------------------------------------------------------ reading

    async def read(self, path: str, size: int) -> bytes:
        if not 0 <= size <= _MAX_SMALL_READ:
            raise ValueError(
                f"invalid small file size {size} for {path} (limit {_MAX_SMALL_READ})"
            )

        async def chunk(offset: int) -> bytes:
            async with gate:
                return await read_range(
                    self._client, path, offset, min(CHUNK_SIZE, size - offset)
                )

        gate = asyncio.Semaphore(_READ_CONCURRENCY)
        return b"".join(
            await asyncio.gather(*(chunk(off) for off in range(0, size, CHUNK_SIZE)))
        )

    async def read_small(self, path: str) -> bytes:
        return await self.read(path, await self._client.get_file_size(path))

    async def manifest(self, path: str) -> dict[str, tuple[str, int]] | None:
        """{relative path: (sha256, size)} for a remote file or tree; None if absent."""
        out = f"{SCRATCH_DIR}\\manifest-{uuid.uuid4().hex}.txt"
        result = await self._client.powershell(
            script("manifest.ps1"), Path=windows_path(path), Out=out
        )
        if result.return_code == 3:
            return None
        if result.return_code != 0:
            raise RuntimeError(
                f"manifest of {path} failed (rc={result.return_code}): {result.stderr or result.stdout}"
            )
        try:
            text = (await self.read_small(out)).decode("utf-8")
        finally:
            await remove_scratch(self._client, out)
        entries: dict[str, tuple[str, int]] = {}
        for line in filter(None, text.split("\n")):
            sha, size, rel = line.split("\t", 2)
            entries[rel.replace("\\", "/")] = (sha, int(size))
        return entries

    # ------------------------------------------------------------------ transfers

    async def write_checked(self, content: bytes, target: str) -> None:
        await self._write_checked(io.BytesIO(content), target)

    async def _write_checked(self, source: BinaryIO, target: str) -> None:
        expected = {"": await self._client.write_stream(target, source)}
        remote = await self.manifest(target)
        if remote != expected:
            raise RuntimeError(
                f"upload to {target} failed verification: {remote} != {expected}"
            )

    async def upload_file(self, source_path: Path | str, target_path: str) -> None:
        target = windows_path(target_path)
        await self.mkdirs([str(PureWindowsPath(target).parent)])
        with await asyncio.to_thread(Path(source_path).open, "rb") as source:
            await self._write_checked(source, target)

    async def upload_dir(self, source_dir: Path | str, target_dir: str) -> None:
        source = Path(source_dir)
        target = PureWindowsPath(windows_path(target_dir))
        # A separate verifier must see empty submission directories too.
        files = []
        dirs = [str(target)]
        for entry in sorted(source.rglob("*")):
            if entry.is_symlink():
                raise ValueError(f"refusing to upload a symbolic link: {entry}")
            if entry.is_dir():
                dirs.append(str(target.joinpath(*entry.relative_to(source).parts)))
            elif entry.is_file():
                files.append(entry)
            else:
                raise ValueError(f"unsupported upload entry: {entry}")
        await self.mkdirs(dirs)
        expected: dict[str, tuple[str, int]] = {}
        for path in files:
            rel = path.relative_to(source).as_posix()
            with await asyncio.to_thread(path.open, "rb") as handle:
                expected[rel] = await self._client.write_stream(
                    str(target / rel), handle
                )
        remote = await self.manifest(str(target)) or {}
        bad = {
            rel: (want, remote.get(rel))
            for rel, want in expected.items()
            if remote.get(rel) != want
        }
        if bad:
            raise RuntimeError(
                f"upload of {source} to {target} failed verification: {bad}"
            )
