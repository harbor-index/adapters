"""Best-effort CONNECT logging for proxy-aware clients, not network isolation.

Run on loopback in the guest. Only HTTPS endpoints on port 443 are supported.
Never log request headers, URLs, or tunnel payloads. This file is imported on
the host as well, and must use only the Python standard library.
"""

from __future__ import annotations

import argparse
import asyncio
import ipaddress
import json
import re
import socket
import time
from dataclasses import dataclass
from pathlib import Path

_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def domain(value: str) -> str:
    """Accept DNS names, not URLs, IP literals, wildcard or suffix patterns."""
    if not isinstance(value, str):
        raise TypeError("Expected a domain name")
    host = value.lower().removesuffix(".")
    labels = host.split(".")
    if (
        len(host) > 253
        or len(labels) < 2
        or labels[-1].isdigit()
        or not all(_LABEL.fullmatch(label) for label in labels)
    ):
        raise ValueError(
            "Expected a domain name (without scheme, wildcard, port or path)"
        )
    return host


@dataclass(frozen=True)
class Policy:
    allow: tuple[str, ...]
    deny: tuple[str, ...] = ()

    @classmethod
    def from_dict(cls, data: dict) -> Policy:
        if not isinstance(data, dict):
            raise TypeError("Expected an egress policy mapping")
        if set(data) - {"allow", "deny"}:
            raise ValueError("Only allow and deny are valid policy keys")
        rules = {}
        for key in ("allow", "deny"):
            values = data.get(key, [])
            if not isinstance(values, list):
                raise TypeError(f"{key} must be a list of domains")
            rules[key] = tuple(dict.fromkeys(map(domain, values)))
        return cls(**rules)

    def allows(self, host: str) -> bool:
        def matches(rule: str) -> bool:
            return host == rule or host.endswith("." + rule)

        return any(map(matches, self.allow)) and not any(map(matches, self.deny))


async def connect(host: str):
    """Validate the system resolver's entire answer before dialing numeric IPs."""
    records = await asyncio.get_running_loop().getaddrinfo(
        host, 443, type=socket.SOCK_STREAM
    )
    addresses = list(
        dict.fromkeys(ipaddress.ip_address(addr[0]) for *_, addr in records)
    )
    for ip in addresses:
        if (
            not ip.is_global
            or ip.is_multicast
            or ip.is_reserved
            or isinstance(ip, ipaddress.IPv6Address)
            and (ip.is_site_local or ip.sixtofour)
        ):
            raise PermissionError("Destination is not a public unicast address")
    for ip in addresses:
        try:
            return await asyncio.open_connection(str(ip), 443)
        except OSError:
            continue
    raise OSError("No reachable address")


async def pump(source, target) -> None:
    while chunk := await source.read(65536):
        target.write(chunk)
        await target.drain()


class Proxy:
    def __init__(self, policy: Policy, log):
        self.policy = policy
        self.log = log

    def record(self, verdict: str, host: str | None = None) -> None:
        event = {"time": time.time(), "host": host, "verdict": verdict}
        print(json.dumps(event), file=self.log, flush=True)

    async def accept(self, reader, writer):
        """Return an upstream stream pair or a short HTTP rejection."""
        host = None
        try:
            async with asyncio.timeout(15):
                head = await reader.readuntil(b"\r\n\r\n")
                line = head.partition(b"\r\n")[0].decode("ascii")
                match = re.fullmatch(r"CONNECT ([^ :]+):443 HTTP/1\.[01]", line)
                if not match:
                    raise ValueError("Expected CONNECT domain:443")
                host = domain(match[1])
                if not self.policy.allows(host):
                    raise PermissionError("Not in allow list")
                return host, await connect(host)
        except (ValueError, asyncio.IncompleteReadError, asyncio.LimitOverrunError):
            status = "400 Bad Request"
        except PermissionError:
            status = "403 Forbidden"
        except OSError:
            status = "502 Bad Gateway"
        self.record(status, host)
        writer.write(
            f"HTTP/1.1 {status}\r\nConnection: close\r\nContent-Length: 0\r\n\r\n".encode()
        )
        await writer.drain()
        return None

    async def handle(self, reader, writer) -> None:
        try:
            upstream = await self.accept(reader, writer)
            if not upstream:
                return
            host, (remote, peer) = upstream
            try:
                self.record("allow", host)
                writer.write(b"HTTP/1.1 200 Connection Established\r\n\r\n")
                await writer.drain()
                async with asyncio.TaskGroup() as group:
                    both = [
                        group.create_task(pump(reader, peer)),
                        group.create_task(pump(remote, writer)),
                    ]
                    _, pending = await asyncio.wait(
                        both, return_when=asyncio.FIRST_COMPLETED
                    )
                    for task in pending:
                        task.cancel()
            except* ConnectionError:
                pass
            finally:
                peer.close()
        except ConnectionError:
            return
        finally:
            writer.close()


async def serve(policy: Policy, log, port: int) -> None:
    proxy = Proxy(policy, log)
    async with await asyncio.start_server(
        proxy.handle, "127.0.0.1", port, limit=65536
    ) as server:
        await server.serve_forever()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--log", required=True)
    args = parser.parse_args()
    policy_file = Path(__file__).with_name("policy.json")
    policy = Policy.from_dict(json.loads(policy_file.read_text(encoding="utf-8")))
    with open(args.log, "a", encoding="utf-8") as log:
        asyncio.run(serve(policy, log, args.port))
