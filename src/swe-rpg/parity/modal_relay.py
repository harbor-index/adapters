import asyncio
import base64
import json
import time
import zlib
from contextlib import asynccontextmanager

import aiohttp

from settings import HOME, MODEL, gateway


@asynccontextmanager
async def modal_relay(box, log):
    check = await box.exec.aio(
        "curl",
        "--silent",
        "--output",
        "/dev/null",
        "--max-time",
        "7",
        "https://raw.githubusercontent.com/",
        timeout=12,
    )
    rc = await check.wait.aio()
    if rc not in (6, 7, 28, 35, 52, 56):
        raise RuntimeError("network isolation check failed: " + str(rc))
    log.with_suffix(".isolated").write_text("outbound blocked, web tools disabled")
    buffer = bytearray()
    ready = asyncio.Event()
    frames = asyncio.Queue(maxsize=16)

    def receive(data):
        buffer.extend(data)
        if len(buffer) > 46000000:
            raise RuntimeError("frame size exceeded")
        while b"\n" in buffer:
            line, _, rest = buffer.partition(b"\n")
            buffer[:] = rest
            if line == b"AXLB_READY":
                ready.set()
            elif ready.is_set() and line.startswith(b"Q "):
                frames.put_nowait(bytes(line))

    p = await box.exec.aio(
        "python3", "-u", "-c", (HOME / "sandbox_http.py").read_text(), text=False, timeout=3850
    )

    async def read_stream():
        async for chunk in p.stdout:
            receive(chunk)
        if not ready.is_set():
            raise RuntimeError("sandbox relay failed to start")

    async def send(ident, raw):
        p.stdin.write(ident + b" " + base64.b64encode(raw) + b"\n")
        await p.stdin.drain.aio()

    def record(**fields):
        with log.open("a") as file:
            print(json.dumps(dict(at=time.time(), **fields)), file=file, flush=True)

    async def pump(session):
        seq = 0
        while True:
            frame = await frames.get()
            _, ident, path, wire = frame.split(b" ", 3)
            if not (
                len(ident) == 16
                and ident.isalnum()
                and path in (b"/v1/messages", b"/v1/messages/count_tokens")
            ):
                raise ValueError("Invalid frame")
            inflater = zlib.decompressobj()
            body = inflater.decompress(base64.b64decode(wire, validate=True), 32000001)
            if len(body) > 32000000 or not inflater.eof:
                raise RuntimeError("invalid request size")
            msg = json.loads(body)
            seq += 1
            model = msg.get("model")
            if model != MODEL and seq <= 360:
                with log.with_suffix(".denied").open("a") as f:
                    print(seq, "unrequested model blocked", file=f)
                await send(ident, b"400 application/json")
                await send(
                    ident,
                    b'{"type":"error","error":{"type":"invalid_request_error","message":"Use only the configured model."}}',
                )
                await send(ident, b"")
                continue
            record(seq=seq, model=str(model)[:75], size=len(body), endpoint=path.decode())
            if model != MODEL or seq > 360:
                await send(ident, b"400 application/json")
                await send(
                    ident,
                    b'{"type":"error","error":{"type":"invalid_request_error","message":"unexpected model or call count"}}',
                )
                await send(ident, b"")
                raise RuntimeError("unexpected model or call count")
            headers = {"Content-Type": "application/json", "anthropic-version": "2023-06-01"}
            async with session.post(
                gateway() + path.decode(), data=body, headers=headers, allow_redirects=False
            ) as r:
                mime = (
                    b"text/event-stream"
                    if "text/event-stream" in r.headers.get("content-type", "")
                    else b"application/json"
                )
                await send(ident, str(r.status).encode() + b" " + mime)
                count = 0
                last_update = time.monotonic()
                last_sent = 0
                sample = bytearray()
                async for chunk in r.content.iter_chunked(32768):
                    if len(sample) < 2500:
                        sample.extend(chunk[:2500])
                    count += len(chunk)
                    if time.monotonic() - last_update > 10:
                        last_update = time.monotonic()
                        log.with_suffix(".stream").write_text(
                            json.dumps({"seq": seq, "bytes": count, "at": time.time()})
                        )
                    p.stdin.write(ident + b" " + base64.b64encode(chunk) + b"\n")
                    if not last_sent or count - last_sent >= 24000:
                        await p.stdin.drain.aio()
                        last_sent = count
                await send(ident, b"")
                record(
                    seq=seq,
                    status=r.status,
                    bytes=count,
                    model_seen=MODEL.encode() in sample,
                    kind=mime.decode(),
                )

    try:
        async with aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=1800, sock_connect=20), trust_env=False
        ) as session:
            async with asyncio.TaskGroup() as group:
                reader = group.create_task(read_stream())
                await asyncio.wait_for(ready.wait(), 32)
                task = group.create_task(pump(session))
                try:
                    yield
                finally:
                    task.cancel()
                    reader.cancel()
    finally:
        p.stdin.write_eof()
        await p.stdin.drain.aio()
