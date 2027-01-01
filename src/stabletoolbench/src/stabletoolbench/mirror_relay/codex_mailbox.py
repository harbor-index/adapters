"""Serial Responses mailbox in a private Compose sidecar with no provider key."""

import base64
import sys
import time
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

ROOT = Path("/tmp/cli")


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        if self.path != "/v1/responses":
            return self.send_error(404)
        try:
            size = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            size = 0
        if not 0 < size <= 8 << 20 or self.headers.get("Content-Encoding", "identity") != "identity":
            return self.send_error(413)
        self.connection.settimeout(25)
        raw = self.rfile.read(size)
        if len(raw) != size:
            return self.send_error(400)
        token = uuid.uuid4().hex
        request = ROOT / (token + ".input")
        reply = ROOT / (token + ".output")
        try:
            tmp = request.with_suffix(".tmp")
            tmp.write_bytes(raw)
            tmp.replace(request)
            deadline = time.monotonic() + 165
            while not reply.is_file():
                if time.monotonic() >= deadline:
                    return self.send_error(504)
                time.sleep(0.1)
            status, body = reply.read_bytes().split(b"\n", 1)
            self.send_response(int(status))
            self.send_header("Content-Type", "text/event-stream" if status == b"200" else "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        finally:
            for path in (request, tmp, reply, request.with_suffix(".chunk")):
                path.unlink(missing_ok=True)


def take():
    for _ in range(65):
        for request in ROOT.glob("*.input"):
            # Keep the claimed bytes stable for the controller download, even
            # if the HTTP deadline expires while the transfer is in progress.
            try:
                request.with_suffix(".claimed").hardlink_to(request)
            except (FileNotFoundError, FileExistsError):
                continue
            print(request.stem)
            return
        time.sleep(0.12)


def append(token, data, final):
    # Replies cross the Daytona command channel in bounded base64 chunks.
    request = ROOT / (token + ".input")
    chunk = request.with_suffix(".chunk")
    if not request.exists():
        request.with_suffix(".claimed").unlink(missing_ok=True)
        chunk.unlink(missing_ok=True)
        print("expired")
        return
    with chunk.open("ab") as out:
        out.write(base64.b64decode(data, validate=True))
    if final == "last":
        # Claim files also prevent a second pickup while the response is sent.
        request.unlink(missing_ok=True)
        request.with_suffix(".claimed").unlink(missing_ok=True)
        try:
            chunk.replace(chunk.with_suffix(".output"))
        except FileNotFoundError:
            print("expired")


if __name__ == "__main__":
    if sys.argv[1] == "serve":
        ROOT.mkdir(mode=0o700, exist_ok=True)
        HTTPServer(("0.0.0.0", 8391), Handler).serve_forever()
    elif sys.argv[1] == "take":
        take()
    elif sys.argv[1] == "append":
        append(*sys.argv[2:])
