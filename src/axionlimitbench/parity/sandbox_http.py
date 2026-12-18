import base64
import queue
import secrets
import sys
import threading
import tty
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

pending = {}
lock = threading.Lock()


class Request(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        path = urlsplit(self.path).path
        size = int(self.headers.get("Content-Length", "0"))
        if path not in ("/v1/messages", "/v1/messages/count_tokens") or not 0 < size <= 32000000:
            self.send_error(400)
            return
        data = self.rfile.read(size)
        ident = secrets.token_hex(8)
        channel = queue.Queue()
        pending[ident] = channel
        try:
            frame = (
                b"Q "
                + ident.encode()
                + b" "
                + path.encode()
                + b" "
                + base64.b64encode(zlib.compress(data, 1))
                + b"\n"
            )
            with lock:
                sys.stdout.buffer.write(frame)
                sys.stdout.buffer.flush()
            status, mime = channel.get(timeout=1810).split(b" ", 1)
            self.send_response(int(status))
            self.send_header("Content-Type", mime.decode())
            self.send_header("Connection", "close")
            self.end_headers()
            while True:
                chunk = channel.get(timeout=1810)
                if not chunk:
                    break
                self.wfile.write(chunk)
                self.wfile.flush()
        finally:
            pending.pop(ident, None)


if sys.stdin.isatty():
    tty.setraw(sys.stdin.fileno())
server = ThreadingHTTPServer(("127.0.0.1", 18429), Request)
threading.Thread(target=server.serve_forever, daemon=True).start()
print("\nAXLB_READY", flush=True)
for line in sys.stdin.buffer:
    ident, data = line.rstrip(b"\n").split(b" ", 1)
    channel = pending.get(ident.decode())
    if channel is not None:
        channel.put(base64.b64decode(data))
