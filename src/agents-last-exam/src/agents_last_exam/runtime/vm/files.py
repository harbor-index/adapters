"""Files on the VM: directories, uploads checked against an in-VM SHA-256
manifest, and small reads. Bringing results back is ``collect``."""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import uuid
from pathlib import Path, PureWindowsPath

from ..guest import script
from .cua import CHUNK_SIZE, CuaServerClient, ExecResult, windows_path

SCRATCH_DIR = r"C:\harbor\jobs"
_READ_CONCURRENCY = 8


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
        if operation == "create" and len(paths) <= 2 and all(
            p.isascii() and len(p) <= 260 for p in paths
        ):
            return await self._client.powershell(command, Operation=operation, Dirs=paths)

        # CUA chunks write_bytes. Neither the number of directories nor their
        # names can grow the command line or change PowerShell syntax.
        data = json.dumps(paths, ensure_ascii=False).encode("utf-8")
        target = rf"{SCRATCH_DIR}\dirs-{uuid.uuid4().hex}.json"
        try:
            await self._client.write_bytes(target, data)
            return await self._client.powershell(
                command, Operation=operation, ListPath=target, Digest=hashlib.sha256(data).hexdigest()
            )
        finally:
            try:
                await self._client.powershell(script("remove.ps1"), Path=target)
            except Exception:
                logging.getLogger(__name__).warning("Could not clean up %s", target, exc_info=True)

    async def mkdirs(self, dirs) -> None:
        result = await self._dirs("create", dirs)
        if result.return_code != 0:
            raise RuntimeError(f"mkdir failed (rc={result.return_code}): {result.stderr or result.stdout}")

    async def ensure_dirs(self, dirs) -> ExecResult | None:
        return await self._dirs("create", dirs) if dirs else None

    async def empty_dirs(self, dirs) -> ExecResult | None:
        return await self._dirs("empty", dirs) if dirs else None

    async def reset_dirs(self, remove_dirs, create_dirs) -> ExecResult:
        result = await self._dirs("remove", remove_dirs) if remove_dirs else ExecResult(0)
        if result.return_code != 0 or not create_dirs:
            return result
        return await self._dirs("create", create_dirs)

    async def is_dir(self, path: str) -> bool:
        return await self._client.exists(windows_path(path), kind="directory")

    async def is_file(self, path: str) -> bool:
        return await self._client.exists(windows_path(path), kind="file")

    # ------------------------------------------------------------------ reading

    async def read(self, path: str, size: int) -> bytes:
        # Chunks are fetched concurrently: on a long cross-border path one
        # connection reads ~10-20 KB/s, and N connections scale nearly N times.
        async def chunk(offset: int, length: int) -> bytes:
            async with gate:
                parts, got = [], 0
                while got < length:
                    raw = await self._client.read_bytes(path, offset=offset + got, length=length - got)
                    if not raw:
                        raise RuntimeError(f"read_bytes {path}@{offset + got}: empty chunk before end of file")
                    parts.append(raw)
                    got += len(raw)
                return b"".join(parts)

        gate = asyncio.Semaphore(_READ_CONCURRENCY)
        spans = [(off, min(CHUNK_SIZE, size - off)) for off in range(0, size, CHUNK_SIZE)]
        return b"".join(await asyncio.gather(*(chunk(off, length) for off, length in spans)))

    async def read_small(self, path: str) -> bytes:
        return await self.read(path, await self._client.get_file_size(path))

    async def manifest(self, path: str) -> dict[str, tuple[str, int]] | None:
        """{relative path: (sha256, size)} for a remote file or tree; None if absent."""
        out = f"{SCRATCH_DIR}\\manifest-{uuid.uuid4().hex}.txt"
        result = await self._client.powershell(script("manifest.ps1"), Path=windows_path(path), Out=out)
        if result.return_code == 3:
            return None
        if result.return_code != 0:
            raise RuntimeError(f"manifest of {path} failed (rc={result.return_code}): {result.stderr or result.stdout}")
        text = (await self.read_small(out)).decode("utf-8")
        await self._client.powershell(script("remove.ps1"), Path=out)
        entries: dict[str, tuple[str, int]] = {}
        for line in filter(None, text.split("\n")):
            sha, size, rel = line.split("\t", 2)
            entries[rel.replace("\\", "/")] = (sha, int(size))
        return entries

    # ------------------------------------------------------------------ transfers

    async def write_checked(self, content: bytes, target: str) -> None:
        await self._client.write_bytes(target, content)
        remote = await self.manifest(target)
        expected = {"": (hashlib.sha256(content).hexdigest(), len(content))}
        if remote != expected:
            raise RuntimeError(f"upload to {target} failed verification: {remote} != {expected}")

    async def upload_file(self, source_path: Path | str, target_path: str) -> None:
        target = windows_path(target_path)
        await self.mkdirs([str(PureWindowsPath(target).parent)])
        await self.write_checked(Path(source_path).read_bytes(), target)

    async def upload_dir(self, source_dir: Path | str, target_dir: str) -> None:
        source = Path(source_dir)
        target = PureWindowsPath(windows_path(target_dir))
        files = sorted(p for p in source.rglob("*") if p.is_file())
        dirs = {str(target)} | {str(target.joinpath(*p.relative_to(source).parts[:-1])) for p in files}
        await self.mkdirs(sorted(dirs))
        expected: dict[str, tuple[str, int]] = {}
        for p in files:
            content = p.read_bytes()
            rel = p.relative_to(source).as_posix()
            await self._client.write_bytes(str(target.joinpath(*rel.split("/"))), content)
            expected[rel] = (hashlib.sha256(content).hexdigest(), len(content))
        remote = await self.manifest(str(target)) or {}
        bad = {rel: (want, remote.get(rel)) for rel, want in expected.items() if remote.get(rel) != want}
        if bad:
            raise RuntimeError(f"upload of {source} to {target} failed verification: {bad}")
