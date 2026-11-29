from __future__ import annotations

import asyncio
import subprocess
import sys

# A published container port as Docker's userland proxy publishes it: connections to host:port in the controller's
# container go to the container's port in the slot service that runs it.


async def pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    while data := await reader.read(65536):
        writer.write(data)
        await writer.drain()
    writer.close()


async def serve(host: str, port: int, target_host: str, target_port: int) -> None:
    async def forward(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            target_reader, target_writer = await asyncio.open_connection(target_host, target_port)
        except OSError:
            writer.close()
            return
        await asyncio.gather(pipe(reader, target_writer), pipe(target_reader, writer), return_exceptions=True)

    server = await asyncio.start_server(forward, host, port)
    print(server.sockets[0].getsockname()[1], flush=True)
    await server.serve_forever()


def start(host: str, port: int, target_host: str, target_port: int) -> tuple[int, int]:
    """A detached relay; returns its pid and the port it listens on (port 0: a free one)."""
    process = subprocess.Popen([sys.executable, "-m", "agentswe_harbor.optimization_native_relay", host, str(port),
                                target_host, str(target_port)], stdout=subprocess.PIPE, start_new_session=True)
    line = process.stdout.readline()
    if not line:
        raise RuntimeError(f"relay {host}:{port} -> {target_host}:{target_port} did not start")
    return process.pid, int(line)


if __name__ == "__main__":
    asyncio.run(serve(sys.argv[1], int(sys.argv[2]), sys.argv[3], int(sys.argv[4])))
