"""Agent-phase egress filter: an HTTP(S) proxy that reaches only the domains a
policy allows.

The same file is the policy model on the harbor host and the proxy inside the
VM (``python egress_proxy.py --policy ... --port ... --log ... --dns ...``), so
it imports nothing but the standard library. Inside the VM the firewall blocks
every outbound connection except this proxy's, and with it name resolution:
the proxy asks the DNS servers itself.

Policy: ``allow`` and ``deny`` are domains; an entry matches the domain and its
subdomains (``example.com`` matches ``api.example.com``), an IP address matches
only itself. ``deny`` wins over ``allow``; an empty ``allow`` lets through
everything not denied. HTTPS is filtered on the CONNECT host, plain HTTP on the
request URL, one request per connection. Every decision is one JSON line in the
log.
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import json
import random
import re
import socket
import struct
import time
import urllib.parse
from dataclasses import dataclass
from typing import Callable

_HOST = re.compile(r"^(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*$")
_MAX_HEAD = 64 * 1024
_CONNECT_TIMEOUT = 15.0
_LINGER = 30.0


def _ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def normalize_host(entry: str, where: str) -> str:
    host = str(entry).strip().lower().rstrip(".")
    if _ip(host) or _HOST.match(host):
        return host
    raise ValueError(f"{where}: {entry!r} is not a domain or IP address "
                     "(write example.com, which already covers its subdomains; no scheme, port, path or *)")


@dataclass(frozen=True)
class Policy:
    allow: tuple[str, ...] = ()
    deny: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: dict, where: str = "policy") -> Policy:
        unknown = set(data) - {"allow", "deny"}
        if unknown:
            raise ValueError(f"{where}: unknown key(s) {', '.join(sorted(unknown))}; only allow and deny")
        lists = {}
        for key in ("allow", "deny"):
            value = data.get(key) or []
            if not isinstance(value, list):
                raise ValueError(f"{where}: {key} must be a list of domains")
            lists[key] = tuple(dict.fromkeys(normalize_host(v, f"{where} {key}[{i}]") for i, v in enumerate(value)))
        return cls(**lists)

    def to_dict(self) -> dict:
        return {"allow": list(self.allow), "deny": list(self.deny)}

    @staticmethod
    def _match(host: str, rules: tuple[str, ...]) -> str | None:
        for rule in rules:
            if host == rule or (not _ip(rule) and not _ip(host) and host.endswith("." + rule)):
                return rule
        return None

    def decide(self, host: str) -> tuple[bool, str]:
        """(allowed, the rule that decided)."""
        host = host.strip().lower().rstrip(".")
        rule = self._match(host, self.deny)
        if rule:
            return False, f"deny {rule}"
        if not self.allow:
            return True, "allow (no allow list)"
        rule = self._match(host, self.allow)
        return (True, f"allow {rule}") if rule else (False, "not in allow")


# ---------------------------------------------------------------- name resolution

def _skip_name(data: bytes, pos: int) -> int:
    while True:
        length = data[pos]
        if length & 0xC0 == 0xC0:
            return pos + 2
        if length == 0:
            return pos + 1
        pos += length + 1


def dns_query(host: str, server: str, timeout: float = 3.0, port: int = 53) -> list[str]:
    """IPv4 addresses for ``host`` from one DNS server (an A query over UDP)."""
    tid = random.randint(0, 0xFFFF)
    question = b"".join(bytes([len(label)]) + label.encode("ascii") for label in host.split(".")) + b"\0"
    packet = struct.pack(">HHHHHH", tid, 0x0100, 1, 0, 0, 0) + question + struct.pack(">HH", 1, 1)
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.settimeout(timeout)
        sock.sendto(packet, (server, port))
        data, _ = sock.recvfrom(4096)
    rid, flags, qdcount, ancount = struct.unpack(">HHHH", data[:8])
    if rid != tid or flags & 0x000F not in (0, 3):
        raise OSError(f"DNS {server}: bad answer for {host} (rcode {flags & 0x000F})")
    pos = 12
    for _ in range(qdcount):
        pos = _skip_name(data, pos) + 4
    addresses = []
    for _ in range(ancount):
        pos = _skip_name(data, pos)
        rtype, _cls, _ttl, rdlength = struct.unpack(">HHIH", data[pos:pos + 10])
        pos += 10
        if rtype == 1 and rdlength == 4:
            addresses.append(socket.inet_ntoa(data[pos:pos + 4]))
        pos += rdlength
    return addresses


def resolver(servers: list[str]) -> Callable[[str], list[str]]:
    def resolve(host: str) -> list[str]:
        if _ip(host):
            return [host]
        errors = []
        for server in servers:
            try:
                found = dns_query(host, server)
            except OSError as exc:
                errors.append(f"{server}: {exc}")
                continue
            if found:
                return found
            errors.append(f"{server}: no A record")
        raise OSError(f"cannot resolve {host}: {'; '.join(errors) or 'no DNS server'}")
    return resolve


# ---------------------------------------------------------------- proxy

class Proxy:
    def __init__(self, policy: Policy, log, resolve: Callable[[str], list[str]]):
        self.policy, self.log, self.resolve = policy, log, resolve

    def record(self, **event) -> None:
        self.log.write(json.dumps({"time": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **event}) + "\n")
        self.log.flush()

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            await self._handle(reader, writer)
        except Exception as exc:  # noqa: BLE001 - one bad connection must not stop the proxy
            self.record(event="error", error=f"{type(exc).__name__}: {exc}")
        finally:
            writer.close()

    async def _handle(self, reader, writer) -> None:
        try:
            head = await reader.readuntil(b"\r\n\r\n")
        except (asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            return
        lines = head.decode("latin-1").split("\r\n")
        parts = lines[0].split(" ")
        if len(parts) != 3:
            return await self._reply(writer, 400, "Bad Request")
        method, target, version = parts
        if method.upper() == "CONNECT":
            host, _, port = target.rpartition(":")
            host = host.strip("[]")
        else:
            url = urllib.parse.urlsplit(target)
            if url.scheme != "http" or not url.hostname:
                return await self._reply(writer, 400, "Bad Request")
            host, port = url.hostname, str(url.port or 80)
        if not host or not port.isdigit():
            return await self._reply(writer, 400, "Bad Request")
        allowed, rule = self.policy.decide(host)
        self.record(event="connect" if method.upper() == "CONNECT" else "http", method=method, host=host,
                    port=int(port), verdict="allow" if allowed else "deny", rule=rule)
        if not allowed:
            return await self._reply(writer, 403, "Forbidden by egress policy")
        try:
            up_reader, up_writer = await self._connect(host, int(port))
        except OSError as exc:
            self.record(event="upstream_error", host=host, port=int(port), error=str(exc))
            return await self._reply(writer, 502, "Bad Gateway")
        try:
            if method.upper() == "CONNECT":
                writer.write(f"{version} 200 Connection Established\r\n\r\n".encode("latin-1"))
                await writer.drain()
                await self._tunnel(reader, writer, up_reader, up_writer)
            else:
                await self._forward(reader, writer, up_reader, up_writer, method, url, version, lines[1:])
        finally:
            up_writer.close()

    async def _connect(self, host: str, port: int):
        addresses = await asyncio.get_running_loop().run_in_executor(None, self.resolve, host)
        last: OSError | None = None
        for address in addresses:
            try:
                async with asyncio.timeout(_CONNECT_TIMEOUT):
                    return await asyncio.open_connection(address, port)
            except (OSError, TimeoutError) as exc:
                last = OSError(f"{address}:{port}: {exc}")
        raise last or OSError(f"no address for {host}")

    @staticmethod
    async def _reply(writer, code: int, text: str) -> None:
        body = f"{code} {text}\n".encode()
        writer.write(f"HTTP/1.1 {code} {text}\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
        await writer.drain()

    @staticmethod
    async def _pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
        try:
            while chunk := await src.read(65536):
                dst.write(chunk)
                await dst.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                if dst.can_write_eof():
                    dst.write_eof()
            except (ConnectionError, OSError):
                pass

    async def _tunnel(self, reader, writer, up_reader, up_writer) -> None:
        tasks = {asyncio.create_task(self._pump(reader, up_writer)), asyncio.create_task(self._pump(up_reader, writer))}
        _, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        if pending:
            _, pending = await asyncio.wait(pending, timeout=_LINGER)
            for task in pending:
                task.cancel()

    async def _forward(self, reader, writer, up_reader, up_writer, method, url, version, header_lines) -> None:
        path = urllib.parse.urlunsplit(("", "", url.path or "/", url.query, ""))
        headers = [h for h in header_lines if h and not h.lower().startswith(("proxy-", "connection:", "keep-alive:"))]
        length = next((int(h.split(":", 1)[1]) for h in headers if h.lower().startswith("content-length:")), 0)
        if any(h.lower().startswith("transfer-encoding:") for h in headers):
            return await self._reply(writer, 411, "Length Required")
        up_writer.write(f"{method} {path} {version}\r\n".encode("latin-1")
                        + "".join(h + "\r\n" for h in headers + ["Connection: close"]).encode("latin-1") + b"\r\n")
        if length:
            up_writer.write(await reader.readexactly(length))
        await up_writer.drain()
        # Only the upstream reply flows back: a second request on this
        # connection, perhaps for another host, is never read.
        await self._pump(up_reader, writer)


async def serve(policy: Policy, port: int, log, resolve, host: str = "127.0.0.1") -> asyncio.Server:
    proxy = Proxy(policy, log, resolve)
    server = await asyncio.start_server(proxy.handle, host, port, limit=_MAX_HEAD)
    proxy.record(event="start", port=port, allow=len(policy.allow), deny=len(policy.deny))
    return server


def main() -> None:
    p = argparse.ArgumentParser(description="agent-phase egress proxy")
    p.add_argument("--policy", required=True, help="policy JSON {allow: [...], deny: [...]}")
    p.add_argument("--port", type=int, required=True)
    p.add_argument("--log", required=True)
    p.add_argument("--dns", required=True, help="comma-separated DNS server addresses")
    args = p.parse_args()
    with open(args.policy, encoding="utf-8") as f:
        policy = Policy.from_dict(json.load(f), args.policy)
    servers = [s for s in args.dns.split(",") if s]
    with open(args.log, "a", encoding="utf-8") as log:
        async def run() -> None:
            server = await serve(policy, args.port, log, resolver(servers))
            async with server:
                await server.serve_forever()
        asyncio.run(run())


if __name__ == "__main__":
    main()
