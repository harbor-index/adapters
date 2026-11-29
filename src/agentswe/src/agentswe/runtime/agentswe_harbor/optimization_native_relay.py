from __future__ import annotations

import asyncio
import subprocess
import sys

# A published container port as Docker's userland proxy publishes it: connections to an address go to the container's
# port. An address is host:port, or the path of a Unix socket: the case slots refuse connections from outside them
# (optimization_worker.SLOT_RULESET), so the controller's side reaches a slot through a socket of the state volume.


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    writer.close()


async def connect(address: str) -> tuple[asyncio.StreamReader, asyncio.StreamWriter]:
    if address.startswith("/"):
        return await asyncio.open_unix_connection(address)
    host, port = address.rsplit(":", 1)
    return await asyncio.open_connection(host, int(port))


async def serve(listen: str, target: str) -> None:
    async def forward(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            target_reader, target_writer = await connect(target)
        except OSError:
            writer.close()
            return
        await asyncio.gather(pipe(reader, target_writer), pipe(target_reader, writer), return_exceptions=True)

    if listen.startswith("/"):
        server = await asyncio.start_unix_server(forward, listen)
        print(listen, flush=True)
    else:
        host, port = listen.rsplit(":", 1)
        server = await asyncio.start_server(forward, host, int(port))
        print(server.sockets[0].getsockname()[1], flush=True)
    await server.serve_forever()


def start(listen: str, target: str) -> tuple[int, int]:
    """A detached relay from host:port (port 0: a free one) to a target; returns its pid and the port it listens on.
    It holds none of the caller's standard streams: a caller that reads a `docker run` to its end (upstream's
    controllers do) would otherwise wait for the relay to exit."""
    process = subprocess.Popen([sys.executable, "-m", "agentswe_harbor.optimization_native_relay", listen, target],
                               stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                               start_new_session=True)
    line = process.stdout.readline()
    if not line:
        raise RuntimeError(f"relay {listen} -> {target} did not start")
    return process.pid, int(line)


if __name__ == "__main__":
    asyncio.run(serve(sys.argv[1], sys.argv[2]))
