"""Carry one Battlesnake seat's HTTP messages over dedicated Docker exec pipes.

The engine-side listener owns the loopback port and supplies response headers.
Each pipe stream is private to one seat. Frames contain a request ID, an integer
HTTP operation or status, and bounded bytes. No Python objects cross the boundary.
"""

import concurrent.futures
import http.client
import http.server
import itertools
import os
import queue
import struct
import sys
import threading


FRAME = struct.Struct("!III")
MAX_REQUEST = 4 * 1024 * 1024
MAX_RESPONSE = 64 * 1024
MAX_CONCURRENT = 64
REQUEST_TIMEOUT = 120  # The native coordinator caps a complete simulation at 120s.
OPERATIONS = [
    ("GET", "/"),
    ("HEAD", "/"),
    ("POST", "/start"),
    ("POST", "/move"),
    ("POST", "/end"),
]


def read_frame(stream, maximum):
    header = stream.read(FRAME.size)
    if len(header) != FRAME.size:
        raise EOFError("Incomplete transport header")
    token, code, size = FRAME.unpack(header)
    if size > maximum:
        raise ValueError("Frame exceeds its byte limit")
    body = stream.read(size)
    if len(body) != size:
        raise EOFError("Incomplete transport body")
    return token, code, body


def write_frame(lock, token, code, body):
    with lock:
        stream = sys.stdout.buffer
        stream.write(FRAME.pack(token, code, len(body)))
        stream.write(body)
        stream.flush()


def serve_player(port):
    lock = threading.Lock()
    slots = threading.BoundedSemaphore(MAX_CONCURRENT)

    def forward(token, operation, body):
        connection = http.client.HTTPConnection(
            "127.0.0.1", port, timeout=REQUEST_TIMEOUT
        )
        try:
            method, path = OPERATIONS[operation]
            headers = {"Content-Type": "application/json"}
            connection.request(method, path, body=body or None, headers=headers)
            response = connection.getresponse()
            data = response.read(MAX_RESPONSE + 1)
            code = response.status
            if len(data) > MAX_RESPONSE or not 200 <= code <= 599:
                code, data = 0, b""
        except (OSError, http.client.HTTPException):
            code, data = 0, b""
        finally:
            connection.close()
        try:
            write_frame(lock, token, code, data)
        finally:
            slots.release()

    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_CONCURRENT) as workers:
        while True:
            token, op, body = read_frame(sys.stdin.buffer, MAX_REQUEST)
            if op >= len(OPERATIONS):
                raise ValueError("Unknown Battlesnake request")
            slots.acquire()
            workers.submit(forward, token, op, body)


def serve_engine(port):
    pending = {}
    lock = threading.Lock()
    output_lock = threading.Lock()
    sequence = itertools.count(1)
    slots = threading.BoundedSemaphore(MAX_CONCURRENT)

    def receive():
        try:
            while True:
                token, status, body = read_frame(sys.stdin.buffer, MAX_RESPONSE)
                if status and not 200 <= status <= 599:
                    raise ValueError("Invalid player status")
                with lock:
                    mailbox = pending.pop(token, None)
                if mailbox is not None:
                    mailbox.put((status, body))
        finally:
            os._exit(1)

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def handle_request(self):
            if not slots.acquire(blocking=False):
                self.send_error(503)
                return
            try:
                self.forward_request()
            finally:
                slots.release()

        def forward_request(self):
            operation = (self.command, self.path)
            if operation not in OPERATIONS:
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self.send_error(400)
                return
            if not 0 <= length <= MAX_REQUEST or self.headers.get("Transfer-Encoding"):
                self.send_error(413)
                return
            self.connection.settimeout(REQUEST_TIMEOUT)
            body = self.rfile.read(length)
            if len(body) != length:
                return
            mailbox = queue.Queue(1)
            with lock:
                token = next(sequence)
                pending[token] = mailbox
            try:
                write_frame(output_lock, token, OPERATIONS.index(operation), body)
                code, reply = mailbox.get(timeout=REQUEST_TIMEOUT)
            except queue.Empty:
                return
            finally:
                with lock:
                    pending.pop(token, None)
            if not code:
                # No live endpoint. The native readiness check must retry.
                return
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(reply)))
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(reply)

        do_POST = do_GET = do_HEAD = handle_request

    with http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler) as server:
        threading.Thread(target=receive, daemon=True).start()
        server.serve_forever()


if __name__ == "__main__":
    mode, number = sys.argv[1:]
    (serve_engine if mode == "engine" else serve_player)(int(number))
