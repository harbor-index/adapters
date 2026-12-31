"""Offline tests for the agent-side `wildagt` client's retry rules."""

import importlib.machinery
import importlib.util
import json
import socket
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from wildagteval import adapter as A

CLIENT = Path(A.__file__).parent / "task-template" / "environment" / "wildagt"


def load_client():
    loader = importlib.machinery.SourceFileLoader("wildagt_client", str(CLIENT))
    spec = importlib.util.spec_from_loader("wildagt_client", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    mod.time = type("NoWait", (), {"sleep": staticmethod(lambda s: None)})  # no waiting between retries
    return mod


@pytest.fixture
def server():
    hits = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _reply(self):
            hits.append((self.command, self.path))
            if self.path == "/slow":
                time.sleep(1.0)
            body = json.dumps({"output": "ok"}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            self._reply()

        def do_POST(self):
            self.rfile.read(int(self.headers.get("Content-Length") or 0))
            self._reply()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield "http://127.0.0.1:%d" % srv.server_address[1], hits
    srv.shutdown()


def test_action_is_not_resent_after_a_lost_answer(server):
    url, hits = server
    c = load_client()
    c.URL = url
    with pytest.raises(SystemExit, match="lost the runtime's answer"):
        c.request("POST", "/slow", {"call": {}}, timeout=0.3)
    time.sleep(1.2)
    assert hits == [("POST", "/slow")]  # exactly one action reached the runtime


def test_falls_back_to_localhost_when_the_name_does_not_resolve(server):
    url, hits = server
    c = load_client()
    c.URL, c.LOCAL_URL = "http://wildagt-runtime.invalid:8000", url
    assert c.request("POST", "/call", {"call": {}}) == {"output": "ok"}
    assert hits == [("POST", "/call")]


def test_only_unsent_requests_count_as_retryable():
    c = load_client()
    assert c.not_sent(urllib.error.URLError(ConnectionRefusedError()))
    assert c.not_sent(urllib.error.URLError(socket.gaierror()))
    assert not c.not_sent(urllib.error.URLError(TimeoutError()))
    assert not c.not_sent(TimeoutError())
    assert not c.not_sent(ConnectionResetError())
