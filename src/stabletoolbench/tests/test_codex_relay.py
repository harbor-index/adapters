"""Offline checks for the optional Codex task copies and Responses transport."""

import json
import shutil
import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from stabletoolbench.mirror_relay import codex, codex_mailbox


class CodexRelayTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.log = self.root / "usage.jsonl"
        self.endpoint = codex.provider("https://example.invalid/v1")
        self.request = {"model": codex.MODEL, "stream": True, "input": "fixture"}
        self.key = "controller-only"

    def send(self, index=1, **overrides):
        body = json.dumps({**self.request, **overrides}).encode()
        return codex.forward(body, self.endpoint, self.key, index, self.log)

    @patch.object(codex, "HTTPSConnection")
    def test_fixed_endpoint_and_budget(self, connect):
        client = connect.return_value
        reply = client.getresponse.return_value
        reply.status = 200
        reply.read.return_value = (
            b'data: {"type":"response.completed","response":{"usage":{"output_tokens":4}}}\n\n'
        )
        result = self.send(index=12, store=True, max_output_tokens=10000, tools=[{"type":"function"}])
        self.assertEqual(result, b"200\n" + reply.read.return_value)
        self.assertEqual(connect.call_args.args[0], "example.invalid")
        self.assertEqual(client.request.call_args.args, ("POST", "/v1/responses"))
        sent = json.loads(client.request.call_args.kwargs["body"])
        self.assertFalse(sent["store"])
        self.assertEqual(sent["max_output_tokens"], 2048)
        self.assertEqual(json.loads(self.log.read_text())["usage"], {"output_tokens": 4})
        self.assertNotIn(self.key, self.log.read_text())
        self.assertNotIn("fixture", self.log.read_text())
        reply.read.return_value = b"data: controller-only"
        self.assertEqual(self.send(), codex.ERROR)

    @patch.object(codex, "HTTPSConnection")
    def test_reject_before_forwarding(self, connect):
        for options in (
            {"index": 13}, {"model": "different"}, {"stream": False},
            {"tools": [{"type": "web_search"}]},
            {"tools": [{"type": "namespace", "tools": [{"type": "mcp"}]}]},
            {"tool_choice": {"type": "web_search"}}, {"previous_response_id": "stored"},
            {"input": [{"content": [{"image_url": "https://example.invalid/image"}]}]},
        ):
            with self.subTest(options=options):
                self.assertEqual(self.send(**options), codex.ERROR)
        connect.assert_not_called()

    def test_expired_mailbox_reply_does_not_affect_next_request(self):
        with patch.object(codex_mailbox, "ROOT", self.root), patch("builtins.print") as output:
            first = self.root / "a.input"
            first.write_bytes(b"first")
            codex_mailbox.take()
            output.assert_called_with("a")
            first.unlink()  # HTTP deadline during the controller download.
            self.assertEqual((self.root / "a.claimed").read_bytes(), b"first")
            (self.root / "b.input").write_bytes(b"second")
            codex_mailbox.append("a", "YWJj", "last")
            output.assert_called_with("expired")
            codex_mailbox.take()
            output.assert_called_with("b")
            codex_mailbox.append("b", "YWJj", "more")
            codex_mailbox.append("b", "ZGVm", "last")
            self.assertEqual((self.root / "b.output").read_bytes(), b"abcdef")
            self.assertEqual(list(self.root.glob("*.claimed")), [])

    @unittest.skipUnless(find_spec("yaml"), "Run in the Harbor environment with PyYAML")
    def test_overlay_preserves_scoring_and_isolation(self):
        import yaml
        source = self.root / "source"
        task = source / "g1-instruction-1073"
        template = Path(codex.__file__).parents[1] / "task-template"
        shutil.copytree(template, task)
        before = {p.relative_to(task):p.read_bytes() for p in task.rglob("*") if p.is_file()}
        output = self.root / "overlay"
        codex.prepare(source, output)
        copy = output / task.name
        for path, data in before.items():
            self.assertEqual((task / path).read_bytes(), data)
            if str(path) not in {"environment/docker-compose.yaml", "environment/Dockerfile"}:
                self.assertEqual((copy / path).read_bytes(), data)
        compose = yaml.safe_load((copy / "environment/docker-compose.yaml").read_text())
        self.assertEqual(compose["services"]["main"]["networks"], ["tools", "cli"])
        self.assertEqual(compose["services"]["inference"]["networks"], ["cli"])
        for name in ("tools", "cli"):
            self.assertTrue(compose["networks"][name]["internal"])
        self.assertIn("codex_install.py", (copy / "environment/Dockerfile").read_text())
        self.assertTrue((copy / "environment/inference/mailbox.py").is_file())
        with self.assertRaises(FileExistsError):
            codex.prepare(source, output)
