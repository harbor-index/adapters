"""Tests for the request-capture check: capture_server.py and compare_requests.py."""

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

PARITY = Path(__file__).resolve().parents[1] / "parity"


def load(name: str):
    spec = importlib.util.spec_from_file_location(name, PARITY / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def request(text: str, image: str = "data:image/jpeg;base64,AAAA") -> dict:
    return {"model": "m", "messages": [{"role": "user", "content": [
        {"type": "image_url", "image_url": {"url": image}}, {"type": "text", "text": text}]}]}


class CompareRequestsTests(unittest.TestCase):
    def setUp(self):
        self.module = load("compare_requests")
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))

    def capture(self, name: str, payloads: list[dict]) -> str:
        path = self.tmp / name
        path.write_text("".join(json.dumps(p) + "\n" for p in payloads), encoding="utf-8")
        return str(path)

    def compare(self, *argv: str) -> tuple[int, str]:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = self.module.main(list(argv))
        return code, out.getvalue()

    def test_identical_captures_pass(self):
        a = self.capture("a.jsonl", [request("q1"), request("q2")])
        b = self.capture("b.jsonl", [request("q2"), request("q1")])
        self.assertEqual(self.compare(a, b)[0], 0)

    def test_a_differing_request_fails(self):
        a = self.capture("a.jsonl", [request("q1")])
        b = self.capture("b.jsonl", [request("q1", image="data:image/jpeg;base64,BBBB")])
        self.assertEqual(self.compare(a, b)[0], 1)

    def test_two_empty_captures_fail(self):
        a, b = self.capture("a.jsonl", []), self.capture("b.jsonl", [])
        code, out = self.compare(a, b)
        self.assertEqual(code, 1)
        self.assertIn("nothing to compare", out)

    def test_captures_without_image_requests_fail(self):
        check = {"model": "m", "messages": [{"role": "user", "content": "hello"}]}
        a, b = self.capture("a.jsonl", [check]), self.capture("b.jsonl", [check])
        self.assertEqual(self.compare(a, b)[0], 1)

    def test_subset_mode_with_an_empty_b_fails(self):
        a, b = self.capture("a.jsonl", [request("q1")]), self.capture("b.jsonl", [])
        self.assertEqual(self.compare(a, b, "--subset")[0], 1)


class CaptureServerTests(unittest.TestCase):
    def test_refuses_an_out_dir_with_an_earlier_capture(self):
        # Appending to an earlier capture would mix two runs' requests.
        module = load("capture_server")
        out = Path(self.enterContext(tempfile.TemporaryDirectory()))
        (out / "requests.jsonl").write_text(json.dumps(request("old")) + "\n")

        class NoServer:
            def __init__(self, *args):
                pass

            def serve_forever(self):
                raise RuntimeError("started serving into the old capture")

        with mock.patch.object(module, "ThreadingHTTPServer", NoServer):
            with self.assertRaisesRegex(SystemExit, "already holds"):
                module.main(["--port", "0", "--out", str(out)])
        self.assertEqual(len((out / "requests.jsonl").read_text().splitlines()), 1)


if __name__ == "__main__":
    unittest.main()
