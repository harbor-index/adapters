"""Client for ALE's cua-server, the ``POST /cmd`` service baked into the
prepared Windows images.

Nothing here knows about a cloud or about harbor: the caller hands over the
endpoint of a VM that is already up.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from pathlib import Path, PureWindowsPath
from typing import Any, BinaryIO, TypeVar

import httpx

CHUNK_SIZE = 1024 * 1024
_RPC_TIMEOUT = 120.0
_RPC_ATTEMPTS = 4
_CONNECTIONS = 16
# Covers the largest (8 MiB) base64-encoded read with room for its envelope.
_MAX_RESPONSE = 16 << 20
_T = TypeVar("_T")


@dataclass(frozen=True)
class ExecResult:
    """Result of a command executed inside the Windows VM."""

    return_code: int
    stdout: str = ""
    stderr: str = ""


def windows_path(path: str | Path) -> str:
    """Normalize harbor's slash-separated paths for Windows APIs."""
    return str(PureWindowsPath(str(path)))


def _argument(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        return ",".join(_argument(item) for item in value)
    return "'" + str(value).replace("'", "''") + "'"


def powershell_command(script: str, **params: Any) -> str:
    """A command line that runs ``script`` with its ``param()`` values bound by
    name. A list binds to an array parameter and must not be empty."""
    if any(isinstance(value, (list, tuple)) and not value for value in params.values()):
        raise ValueError("an array parameter needs at least one value")
    bound = "".join(f" -{name} {_argument(value)}" for name, value in params.items())
    encoded = base64.b64encode(
        ("& {\n" + script + "\n}" + bound).encode("utf-16-le")
    ).decode("ascii")
    return f"powershell -NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand {encoded}"


class CuaServerClient:
    """Async client for the CUA ``POST /cmd`` JSON/SSE endpoint. Connections are
    kept alive and reused: a transfer is thousands of requests to one VM."""

    def __init__(
        self,
        endpoint: str,
        *,
        rpc_timeout: float = _RPC_TIMEOUT,
        attempts: int = _RPC_ATTEMPTS,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        if not endpoint.startswith(("http://", "https://")):
            raise ValueError("CUA endpoint must start with http:// or https://")
        self._url = endpoint.rstrip("/") + "/cmd"
        self._attempts = attempts
        # CUA is exposed on the VM's own IP. Local HTTP proxies can return a
        # misleading 502 for that address, so this control channel ignores
        # proxy environment variables and connects directly.
        self._http = httpx.AsyncClient(
            timeout=rpc_timeout,
            trust_env=False,
            transport=transport,
            limits=httpx.Limits(max_connections=_CONNECTIONS),
        )

    async def close(self) -> None:
        await self._http.aclose()

    @staticmethod
    def _parse(raw: bytes) -> dict[str, Any]:
        stripped = raw.strip()
        if stripped.startswith(b"data:"):
            for line in stripped.splitlines():
                if line.startswith(b"data:"):
                    return json.loads(line[5:].strip().lstrip(b"\xef\xbb\xbf"))
        return json.loads(stripped)

    async def _request(self, command: str, params: Mapping[str, Any]) -> dict[str, Any]:
        """Exactly one RPC. The caller chooses the idempotent unit of retry."""
        body = {"command": command, "params": dict(params)}
        async with self._http.stream("POST", self._url, json=body) as response:
            response.raise_for_status()
            raw = bytearray()
            async for chunk in response.aiter_bytes():
                if len(raw) + len(chunk) > _MAX_RESPONSE:
                    raise RuntimeError(
                        f"CUA {command} response exceeds {_MAX_RESPONSE} bytes"
                    )
                raw.extend(chunk)
            return self._parse(bytes(raw))

    async def _retry(self, command: str, send: Callable[[], Awaitable[_T]]) -> _T:
        last_error: Exception | None = None
        for attempt in range(self._attempts):
            try:
                return await send()
            except httpx.HTTPStatusError as exc:
                raise RuntimeError(
                    f"runtime_protocol_error: CUA command {command!r} returned HTTP {exc.response.status_code}"
                ) from exc
            except json.JSONDecodeError as exc:
                raise RuntimeError(
                    f"runtime_protocol_error: CUA command {command!r} returned invalid JSON"
                ) from exc
            except httpx.TransportError as exc:  # no answer: refused, reset, timed out
                last_error = exc
                if attempt + 1 < self._attempts:
                    await asyncio.sleep(2 * (attempt + 1))
        category = "runtime_port_unreachable"
        if isinstance(last_error, httpx.TimeoutException):
            category = "runtime_port_unreachable: timeout"
        elif "refused" in str(last_error).lower():
            category = "runtime_port_unreachable: connection_refused"
        raise RuntimeError(
            f"{category}: CUA command {command!r} failed after {self._attempts} attempts: "
            f"{type(last_error).__name__}: {last_error}"
        )

    async def call(self, command: str, params: Mapping[str, Any]) -> dict[str, Any]:
        return await self._retry(command, lambda: self._request(command, params))

    async def _checked(self, command: str, params: Mapping[str, Any]) -> dict[str, Any]:
        result = await self.call(command, params)
        if not result.get("success", False):
            raise RuntimeError(f"CUA {command} failed: {result.get('error')}")
        return result

    async def run_command(
        self, command: str, *, timeout_sec: int | None = None
    ) -> ExecResult:
        payload: dict[str, Any] = {"command": command}
        if timeout_sec is not None:
            payload["timeout_sec"] = timeout_sec
        result = await self.call("run_command", payload)
        if not result.get("success", False):
            raise RuntimeError(f"CUA run_command rejected: {result.get('error')}")
        return ExecResult(
            return_code=int(result.get("return_code", 0)),
            stdout=str(result.get("stdout") or ""),
            stderr=str(result.get("stderr") or ""),
        )

    async def powershell(self, script: str, **params: Any) -> ExecResult:
        """Run a guest script inline, with its parameters bound by name."""
        return await self.run_command(powershell_command(script, **params))

    async def exists(self, path: str, *, kind: str) -> bool:
        if kind not in {"file", "directory"}:
            raise ValueError("kind must be file or directory")
        return bool(
            (await self._checked(f"{kind}_exists", {"path": windows_path(path)})).get(
                "exists"
            )
        )

    async def get_file_size(self, path: str) -> int:
        return int(
            (await self._checked("get_file_size", {"path": windows_path(path)})).get(
                "size", 0
            )
        )

    async def write_bytes(self, path: str, content: bytes) -> None:
        await self.write_stream(path, io.BytesIO(content))

    async def write_stream(self, path: str, source: BinaryIO) -> tuple[str, int]:
        """Stream a seekable file. Return the manifest entry for the bytes sent."""
        target = windows_path(path)

        async def upload() -> tuple[str, int]:
            # CUA has append but no write-at-offset. If a reply was lost, the
            # VM may already have appended this chunk. Restart with truncate.
            source.seek(0)
            digest, size = hashlib.sha256(), 0
            # Always send the first chunk, even for a zero-byte file.
            chunk = await asyncio.to_thread(source.read, CHUNK_SIZE)
            while True:
                result = await self._request(
                    "write_bytes",
                    {
                        "path": target,
                        "content_b64": base64.b64encode(chunk).decode("ascii"),
                        "append": size > 0,
                    },
                )
                if not result.get("success", False):
                    raise RuntimeError(f"CUA write_bytes failed: {result.get('error')}")

                digest.update(chunk)
                size += len(chunk)
                chunk = await asyncio.to_thread(source.read, CHUNK_SIZE)
                if not chunk:
                    break
            return digest.hexdigest(), size

        return await self._retry("write_bytes", upload)

    async def read_bytes(self, path: str, *, offset: int, length: int) -> bytes:
        result = await self._checked(
            "read_bytes",
            {"path": windows_path(path), "offset": offset, "length": length},
        )
        data = base64.b64decode(result.get("content_b64") or "", validate=True)
        if len(data) > length:
            raise RuntimeError(f"CUA returned more than the requested {length} bytes")
        return data
