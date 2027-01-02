"""Offline tests for the independent Appendix E runner."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import pyarrow as pa
import pyarrow.parquet as pq

from parity import original


def fixture(qid):
    return {
        "id": qid,
        "question": "Which direction? →",
        "choices": ["A. Left", "B. Right"],
        "answer": "B",
        "view1": {"bytes": b"\xff\xd8\xff1"},
        "view2": {"bytes": b"\xff\xd8\xff2"},
        "view3": {"bytes": b"\xff\xd8\xff3"},
    }


class OriginalTests(unittest.TestCase):
    def test_answer(self):
        for answer in [
            "B",
            " (B). ",
            "[B]",
            "`B`",
            "**B**",
            "Answer: B",
            "Thoughts\nFinal answer: (B)",
        ]:
            with self.subTest(answer=answer):
                self.assertEqual(original.extract_answer(answer), "B")
        for answer in [
            "",
            "b",
            "Y",
            "A or B",
            "A, B",
            "A\nB",
            "Answer: A\nAnswer: B",
            "Answer: B or A",
            "(B",
        ]:
            with self.subTest(answer=answer):
                self.assertIsNone(original.extract_answer(answer))

    def test_protocol(self):
        payload = original.build_payload(fixture("one"), "provider/model")
        self.assertEqual(payload["model"], "provider/model")
        self.assertEqual((payload["max_tokens"], payload["temperature"]), (2048, 0))
        system, user = payload["messages"]
        self.assertEqual(system["role"], "system")
        self.assertIn("Output only one uppercase option letter", system["content"])
        self.assertEqual(user["role"], "user")
        expected = [
            {
                "type": "image_url",
                "image_url": {
                    "url": "data:image/jpeg;base64,/9j/" + tail,
                    "detail": "auto",
                },
            }
            for tail in ["MQ==", "Mg==", "Mw=="]
        ]
        expected.append(
            {"type": "text", "text": "Which direction? →\n\nA. Left\nB. Right"}
        )
        self.assertEqual(user["content"], expected)

    def test_offline_run(self):
        with tempfile.TemporaryDirectory(dir=Path(__file__).parent) as tmp:
            root = Path(tmp)
            (root / "data").mkdir()
            dataset = root / "data/example.parquet"
            pq.write_table(
                pa.Table.from_pylist([fixture("one"), fixture("two")]), dataset
            )
            source = {"example": hashlib.sha256(dataset.read_bytes()).hexdigest()}
            ids, out = root / "ids.txt", root / "out.jsonl"
            ids.write_text("two\none\n", encoding="utf-8")
            args = [
                "--source-dir",
                str(root),
                "--task-ids-file",
                str(ids),
                "--model",
                "vlm",
                "--output",
                str(out),
            ]
            with (
                patch.object(original, "SOURCE_SHA256", source),
                patch.dict(sys.modules, {"openai": None}),
            ):
                original.main(args)
                rows = [
                    json.loads(line)
                    for line in out.read_text(encoding="utf-8").splitlines()
                ]
                self.assertEqual([row["id"] for row in rows], ["two", "one"])
                self.assertEqual(set(rows[0]), {"id", "model", "payload_sha256"})
                payload = original.build_payload(fixture("two"), "vlm")
                content = json.dumps(
                    payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True
                )
                self.assertEqual(
                    rows[0]["payload_sha256"],
                    hashlib.sha256(content.encode()).hexdigest(),
                )
                with self.assertRaises(FileExistsError):
                    original.main(args)
                for invalid in ["one\none", "", "unknown"]:
                    ids.write_text(invalid, encoding="utf-8")
                    with self.assertRaises(ValueError):
                        original.load_rows(root, ids)
                ids.write_text("one", encoding="utf-8")
                dataset.write_bytes(b"changed file")
                with self.assertRaisesRegex(ValueError, "corrupt"):
                    original.load_rows(root, ids)

    def test_mock_completions(self):
        client = Mock()
        choice = SimpleNamespace(
            message=SimpleNamespace(content="B"), finish_reason="stop"
        )
        client.chat.completions.create.return_value = SimpleNamespace(
            model="snapshot", choices=[choice], usage=None
        )
        with patch.dict(
            sys.modules, {"openai": SimpleNamespace(APIError=RuntimeError)}
        ):
            row = fixture("one")
            self.assertTrue(original.evaluate(row, "vlm", client)["correct"])
            choice.message.content = ""
            self.assertFalse(original.evaluate(row, "vlm", client)["correct"])
            choice.finish_reason = "content_filter"
            self.assertIsNone(original.evaluate(row, "vlm", client)["correct"])
            client.chat.completions.create.side_effect = RuntimeError("not for logs")
            result = original.evaluate(row, "vlm", client)
            self.assertTrue(result["failed_call"])
            self.assertNotIn("not for logs", str(result))


if __name__ == "__main__":
    unittest.main()
