"""Test the paired runner with local responses only."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pyarrow as pa
import pyarrow.parquet as pq

from longrca_bench.adapter import SHA256, LongRCABenchAdapter, slug
from longrca_bench.all_at_once import build_prompt, predict
from longrca_bench.source import run_round, source_prompts


class AllAtOnceTests(unittest.IsolatedAsyncioTestCase):
    async def test_single_request_with_complete_history(self):
        history = '{"step":0,"name":"甲"}\n{"step":1,"name":"乙"}\n'
        prompt = build_prompt("Diagnose the log.\n", history)
        self.assertTrue(prompt.endswith(history))
        answer = {"question_ID": "x", "predicted_role": "甲", "predicted_step": 1}
        api = fake_api(json.dumps(answer))
        with patch.dict(sys.modules, litellm=api):
            prediction, metadata = await predict("example", prompt)
        api.acompletion.assert_awaited_once()
        kwargs = api.acompletion.await_args.kwargs
        self.assertEqual(kwargs["messages"], [{"role": "user", "content": prompt}])
        self.assertEqual(prediction, answer)
        self.assertEqual(metadata["n_output_tokens"], 12)

    async def test_optional_markdown_fences(self):
        answer = {"question_ID": "x", "predicted_role": "甲", "predicted_step": 0}
        raw = json.dumps(answer)
        for text in [
            raw,
            f"```json\n{raw}\n```",
            f"```\n{raw}\n```",
            f"  ```JSON\r\n{raw}\r\n```  ",
        ]:
            with (
                self.subTest(text=text),
                patch.dict(sys.modules, litellm=fake_api(text)),
            ):
                prediction, metadata = await predict("example", "history")
                self.assertEqual(prediction, answer)
                self.assertEqual(metadata["status"], "parsed")

    async def test_rejects_ambiguous_or_invalid_responses(self):
        block = '```json\n{"question_ID": "x"}\n```'
        for text in [
            None,
            [],
            "null",
            "```json\n[]\n```",
            "```json\n{bad}\n```",
            "```python\n{}\n```",
            "Answer:\n" + block,
            block + "\nDone",
            block + "\n" + block,
            block[:-3],
        ]:
            with (
                self.subTest(text=text),
                patch.dict(sys.modules, litellm=fake_api(text)),
            ):
                prediction, metadata = await predict("example", "history")
                self.assertEqual(prediction, {})
                self.assertEqual(metadata["status"], "unparseable")

    async def test_overflow_and_parse_failures_stay_in_denominator(self):
        api = fake_api("bad JSON")
        api.acompletion.side_effect = [OverflowError(), api.acompletion.return_value]
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.dict(sys.modules, litellm=api),
            patch(
                "longrca_bench.source.source_prompts",
                return_value=[("a", "1"), ("b", "2")],
            ),
        ):
            out = Path(tmp) / "records.jsonl"
            await run_round(Path("unused"), "example", out)
            rows = [json.loads(line) for line in out.read_text().splitlines()]
            self.assertEqual([r["question_ID"] for r in rows], ["a", "b"])
            self.assertEqual(
                [r["status"] for r in rows], ["context_overflow", "unparseable"]
            )
            self.assertEqual([r["prediction"] for r in rows], [{}, {}])
            with self.assertRaises(FileExistsError):
                await run_round(Path("unused"), "example", out)

    async def test_service_errors_are_not_predictions(self):
        api = fake_api("")
        api.acompletion.side_effect = ConnectionError()
        with patch.dict(sys.modules, litellm=api), self.assertRaises(ConnectionError):
            await predict("example", "log")

    def test_source_and_harbor_use_identical_inputs(self):
        rows = [
            {
                "question_ID": f"{source}__{i}",
                "history": [{"step": 0, "name": "worker", "content": f"第一步 {i}"}],
                "mistake_step": 0,
                "mistake_agent": "private-label",
            }
            for source in "abcde"
            for i in range(13)
        ]
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            parquet = root / "source.parquet"
            pq.write_table(pa.Table.from_pylist(rows), parquet)
            digest = hashlib.sha256(parquet.read_bytes()).hexdigest()
            adapter = LongRCABenchAdapter(
                root / "tasks", split="parity", parquet=parquet
            )
            with patch.dict(SHA256, full=digest):
                adapter.run()
                prompts = dict(source_prompts(parquet))
            self.assertEqual(len(prompts), 60)
            for qid, prompt in prompts.items():
                task = adapter.output_dir / slug(qid)
                self.assertNotIn("private-label", prompt)
                self.assertEqual(
                    prompt,
                    build_prompt(
                        (task / "instruction.md").read_text(),
                        (task / "environment/history.jsonl").read_text(),
                    ),
                )

    def test_rejects_unpinned_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "source"
            src.write_bytes(b"untrusted")
            with self.assertRaisesRegex(ValueError, "pinned"):
                list(source_prompts(src))


def fake_api(text):
    response = SimpleNamespace(
        choices=[SimpleNamespace(message=SimpleNamespace(content=text))],
        usage=SimpleNamespace(prompt_tokens=40, completion_tokens=12),
    )
    return SimpleNamespace(
        acompletion=AsyncMock(return_value=response),
        ContextWindowExceededError=OverflowError,
    )
