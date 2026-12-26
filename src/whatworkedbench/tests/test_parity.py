"""Exercise the shared agent and source path without a provider or Docker."""

import asyncio
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from whatworkedbench.adapter import WhatWorkedBenchAdapter
from whatworkedbench.calculator import calculate
from whatworkedbench.parity import TOOLS, ToolRejected, parse_call, run_episode
from whatworkedbench.source import prepare, run_round

ARCHIVE = os.environ.get("WHATWORKEDBENCH_ARCHIVE")
IMAGE = "sha256:" + "a" * 64


def reply(*commands):
    calls = [
        {
            "id": str(i),
            "type": "function",
            "function": {"name": name, "arguments": json.dumps(args)},
        }
        for i, (name, args) in enumerate(commands)
    ]
    message = SimpleNamespace(
        model_dump=lambda **kw: {"role": "assistant", "tool_calls": calls}
    )
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=message, finish_reason="tool_calls" if calls else "stop"
            )
        ],
        usage=SimpleNamespace(prompt_tokens=3, completion_tokens=1),
    )


@patch.dict(os.environ, WWB_CALCULATOR_IMAGE=IMAGE)
class LoopTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop("WWB_MAX_TOKENS", None)
        os.environ.pop("WWB_TEMPERATURE", None)
        os.environ.pop("WWB_SUBMIT_ON_EXHAUSTION", None)
        self.dispatch = AsyncMock(
            return_value={"instance": "task", "remaining": 100, "observations": {}}
        )
        self.messages = [{"role": "system", "content": "original"}]
        self.request = self.enterContext(patch("whatworkedbench.parity.complete"))

    async def run_loop(self):
        return await run_episode("fixture", self.messages, self.dispatch)

    async def test_gated_tools_and_stop_on_first_submission(self):
        self.assertEqual(
            {t["function"]["name"] for t in TOOLS},
            {"status", "observe_many", "calculate_python", "submit_diagnosis"},
        )
        self.request.side_effect = [
            reply(
                ("score", {}),
                ("submit_diagnosis", {"predictions_json": '{"00":1,"00":2}'}),
            ),
            reply(
                ("submit_diagnosis", {"estimator": "ridge_pair"}),
                ("observe_many", {"masks": ["11"]}),
            ),
        ]
        self.dispatch.side_effect = [
            self.dispatch.return_value,
            self.dispatch.return_value,
            self.dispatch.return_value,
            {"closed": True, "credits_remaining": 4, "estimator": "ridge_pair"},
        ]
        report = await self.run_loop()
        self.assertEqual(report["status"], "submitted")
        self.assertEqual(report["n_input_tokens"], 6)
        self.assertEqual(report["n_output_tokens"], 2)
        self.assertEqual(self.dispatch.await_count, 4)
        self.dispatch.assert_awaited_with("submit", {"estimator": "ridge_pair"})
        self.assertEqual(len(self.messages), 1)
        last = self.request.await_args.kwargs["messages"]
        self.assertTrue(all("error" in json.loads(m["content"]) for m in last[-2:]))
        self.assertEqual(report["max_tokens"], 32768)
        self.assertEqual(report["temperature"], 0)
        self.assertEqual(self.request.await_args.kwargs["temperature"], 0)
        self.assertTrue(
            all(t.kwargs["max_tokens"] == 32768 for t in self.request.await_args_list)
        )
        self.assertEqual(report["truncated_turns"], [])

    async def test_longer_limit_and_truncation_diagnostics(self):
        os.environ["WWB_MAX_TOKENS"] = "65536"
        os.environ["WWB_THINKING"] = "disabled"
        first = reply(("status", {}))
        first.choices[0].finish_reason = "length"
        last = reply()
        last.choices[0].finish_reason = "length"
        self.request.side_effect = [first, last]
        report = await self.run_loop()
        self.assertEqual(report["status"], "no_submission")
        self.assertEqual(report["finish_reason"], "length")
        self.assertEqual(report["truncated_turns"], [1, 2])
        self.assertEqual(report["max_tokens"], 65536)
        self.assertEqual(report["thinking"], "disabled")
        self.assertTrue(
            all(t.kwargs["max_tokens"] == 65536 for t in self.request.await_args_list)
        )

    async def test_submission_format_uses_both_counters_and_no_default_answer(self):
        os.environ["WWB_SUBMIT_ON_EXHAUSTION"] = "1"
        self.request.side_effect = [
            reply(("status", {})),
            reply(("status", {})),
            reply(("status", {})),
            reply(),
        ]
        state = self.dispatch.return_value
        self.dispatch.side_effect = [
            state,
            {**state, "credits_remaining": 1, "calculations_remaining": 0},
            {**state, "credits_remaining": 0, "calculations_remaining": 1},
            {**state, "credits_remaining": 0, "calculations_remaining": 0},
        ]
        report = await self.run_loop()
        self.assertEqual(report["status"], "no_submission")
        self.assertEqual(report["submission_format_turns"], [4])
        self.assertTrue(report["submit_on_exhaustion"])
        for request in self.request.await_args_list[:3]:
            self.assertNotIn("tool_choice", request.kwargs)
        self.assertEqual(
            self.request.await_args.kwargs["tool_choice"],
            {"type": "function", "function": {"name": "submit_diagnosis"}},
        )
        for call in self.dispatch.await_args_list:
            self.assertEqual(call.args, ("status", None))

    async def test_invalid_model_submission_still_rejected_after_exhaustion(self):
        os.environ["WWB_SUBMIT_ON_EXHAUSTION"] = "1"
        self.request.side_effect = [
            reply(("status", {})),
            reply(("submit_diagnosis", {})),
            reply(("submit_diagnosis", {"estimator": "ridge_main"})),
        ]
        state = dict(
            self.dispatch.return_value, credits_remaining=0, calculations_remaining=0
        )
        self.dispatch.side_effect = [
            self.dispatch.return_value,
            state,
            state,
            {**state, "closed": True, "estimator": "ridge_main"},
        ]
        report = await self.run_loop()
        self.assertTrue(report["tools"][1]["rejected"])
        self.assertEqual(report["submission_format_turns"], [2, 3])
        self.dispatch.assert_awaited_with("submit", {"estimator": "ridge_main"})

    async def test_temperature_is_validated_and_recorded(self):
        for invalid in ["-1", "inf", "nan", "3", "invalid"]:
            os.environ["WWB_TEMPERATURE"] = invalid
            with self.assertRaises(ValueError):
                await self.run_loop()
        self.request.assert_not_awaited()
        os.environ["WWB_TEMPERATURE"] = "0.6"
        self.request.side_effect = [reply(("status", {})), reply()]
        report = await self.run_loop()
        self.assertEqual(report["temperature"], 0.6)
        for call in self.request.await_args_list:
            self.assertEqual(call.kwargs["temperature"], 0.6)

    async def test_bad_limit_stops_before_first_request(self):
        for invalid in ["-1", "0", "invalid"]:
            os.environ["WWB_MAX_TOKENS"] = invalid
            with self.assertRaises(ValueError):
                await self.run_loop()
        self.request.assert_not_awaited()
        self.dispatch.assert_not_awaited()

    async def test_turn_limit_and_missing_submission(self):
        self.request.return_value = reply(("status", {}))
        self.assertEqual((await self.run_loop())["status"], "turn_limit")
        self.assertEqual(self.request.await_count, 64)
        self.request.return_value = reply()
        self.assertEqual((await self.run_loop())["status"], "no_submission")

    async def test_deliberation_uses_the_remaining_session_time(self):
        async def slow_model(**kwargs):
            await asyncio.sleep(2)
            return reply()

        self.request.side_effect = slow_model
        self.dispatch.return_value["remaining"] = 0.01
        self.assertEqual((await self.run_loop())["status"], "time_limit")
        self.assertLessEqual(self.request.await_args.kwargs["timeout"], 0.01)

    async def test_no_python_after_calculation_quota_exhaustion(self):
        self.request.side_effect = [
            reply(("calculate_python", {"code": "print(123)"})),
            reply(),
        ]
        self.dispatch.side_effect = [
            self.dispatch.return_value,
            ToolRejected("Calculation unavailable"),
            {
                **self.dispatch.return_value,
                "credits_remaining": 0,
                "calculations_remaining": 0,
                "elapsed": 74,
                "remaining": 1726,
            },
        ]
        with patch("whatworkedbench.parity.calculate") as calculate_mock:
            report = await self.run_loop()
            calculate_mock.assert_not_awaited()
        self.assertEqual(self.dispatch.await_args_list[1].args, ("calculate", None))
        self.dispatch.assert_awaited_with("status", None)
        self.assertTrue(report["tools"][0]["rejected"])
        last = self.request.await_args.kwargs["messages"][-1]
        receipt = json.loads(last["content"])
        self.assertEqual(receipt["error"], "Calculation unavailable")
        self.assertEqual(receipt["remaining"], 1726)
        self.assertEqual(receipt["elapsed"], 74)
        self.assertEqual(receipt["credits_remaining"], 0)
        self.assertEqual(receipt["calculations_remaining"], 0)
        self.assertEqual(
            receipt["available_tools"], ["status", "observe_many", "submit_diagnosis"]
        )
        self.assertIn("measurement_limit", receipt)
        self.assertIn("calculation_limit", receipt)
        self.assertEqual(report["status"], "no_submission")

    async def test_authoritative_deadline_stops_on_tool_rejection(self):
        self.request.return_value = reply(("status", {}))
        self.dispatch.side_effect = [
            self.dispatch.return_value,
            ToolRejected("Time budget exhausted"),
        ]
        self.assertEqual((await self.run_loop())["status"], "time_limit")
        self.assertEqual(self.dispatch.await_count, 2)

    async def test_deadline_during_rejection_receipt(self):
        self.request.return_value = reply(("score", {}))
        self.dispatch.side_effect = [
            self.dispatch.return_value,
            ToolRejected("Time budget exhausted"),
        ]
        self.assertEqual((await self.run_loop())["status"], "time_limit")
        self.assertEqual(self.dispatch.await_count, 2)

    async def test_status_failure_after_rejection_is_not_a_model_failure(self):
        self.request.return_value = reply(("score", {}))
        self.dispatch.side_effect = [
            self.dispatch.return_value,
            RuntimeError("broker unavailable"),
        ]
        with self.assertRaisesRegex(RuntimeError, "broker unavailable"):
            await self.run_loop()

    async def test_exhausted_calculator_is_removed_for_this_episode_only(self):
        self.request.side_effect = [
            reply(("calculate_python", {"code": "print(1)"})),
            reply(),
            reply(),
        ]
        state = self.dispatch.return_value
        self.dispatch.side_effect = [
            state,
            state,
            {**state, "calculations_remaining": 0},
            state,
        ]
        with patch(
            "whatworkedbench.parity.calculate",
            return_value={"output": "1", "exit_code": 0},
        ):
            await self.run_loop()
            await self.run_loop()
        tools = [
            {t["function"]["name"] for t in turn.kwargs["tools"]}
            for turn in self.request.await_args_list
        ]
        self.assertEqual(tools[1], tools[0] - {"calculate_python"})
        self.assertEqual(tools[2], tools[0])

    async def test_transport_errors_are_not_scored(self):
        self.request.side_effect = TimeoutError("provider")
        with self.assertRaisesRegex(TimeoutError, "provider"):
            await self.run_loop()
        self.request.side_effect = [reply(("status", {}))]
        self.dispatch.side_effect = [self.dispatch.return_value, RuntimeError("broker")]
        with self.assertRaisesRegex(RuntimeError, "broker"):
            await self.run_loop()

    async def test_calculation_only_sends_observations_and_code_to_isolated_process(
        self,
    ):
        program = 'print("marker")'
        with patch(
            "subprocess.run", return_value=SimpleNamespace(stdout=b"0\nmarker\n")
        ) as docker:
            self.assertEqual(
                await calculate(program, {"00": 0.1}),
                {"exit_code": 0, "output": "marker\n"},
            )
        command = docker.call_args.args[0]
        self.assertIn("--network=none", command)
        self.assertIn("--read-only", command)
        self.assertIn(IMAGE, command)
        self.assertNotIn(program, " ".join(command))
        self.assertIn(program.encode(), docker.call_args.kwargs["input"])
        self.assertNotIn("shell", docker.call_args.kwargs)

    def test_submission_modes(self):
        with self.assertRaises(ValueError):
            parse_call(
                "submit_diagnosis", '{"estimator":"ridge_main","predictions_json":"{}"}'
            )
        with self.assertRaises(ValueError):
            parse_call("submit_diagnosis", '{"estimator":"other"}')
        self.assertEqual(
            parse_call(
                "submit_diagnosis", json.dumps({"predictions_json": '{"00":0.5}'})
            ),
            ("submit", {"predictions_json": {"00": 0.5}}),
        )


class ProviderTests(unittest.IsolatedAsyncioTestCase):
    async def test_provider_thinking_switch_is_explicit(self):
        from whatworkedbench.parity import complete

        provider = SimpleNamespace(acompletion=AsyncMock())
        with (
            patch.dict(sys.modules, litellm=provider),
            patch.dict(
                os.environ, WWB_REASONING_EFFORT="none", WWB_THINKING="disabled"
            ),
        ):
            await complete(model="fixture")
            provider.acompletion.assert_awaited_once_with(
                model="fixture",
                extra_body={
                    "reasoning_effort": "none",
                    "thinking": {"type": "disabled"},
                },
            )
            os.environ["WWB_THINKING"] = "typo"
            with self.assertRaisesRegex(ValueError, "WWB_THINKING"):
                await complete(model="fixture")
            self.assertEqual(provider.acompletion.await_count, 1)

    async def test_thinking_mode_is_opt_in(self):
        from whatworkedbench.parity import complete

        provider = SimpleNamespace(acompletion=AsyncMock())
        with (
            patch.dict(sys.modules, litellm=provider),
            patch.dict(os.environ, WWB_REASONING_EFFORT="low", WWB_THINKING=""),
        ):
            await complete(model="fixture")
            provider.acompletion.assert_awaited_with(
                model="fixture", extra_body={"reasoning_effort": "low"}
            )
            del os.environ["WWB_REASONING_EFFORT"]
            await complete(model="fixture")
            provider.acompletion.assert_awaited_with(model="fixture")


@unittest.skipUnless(ARCHIVE, "requires WHATWORKEDBENCH_ARCHIVE")
@patch.dict(os.environ, WWB_CALCULATOR_IMAGE=IMAGE)
class SourceTests(unittest.IsolatedAsyncioTestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        cls.tasks = cls.root / "tasks"
        WhatWorkedBenchAdapter(cls.tasks, archive=Path(ARCHIVE), split="parity").run()

    def test_refuse_wrong_archive_split_and_prompt(self):
        path = self.tasks / "spambase/environment/messages.json"
        with self.assertRaisesRegex(ValueError, "pinned"):
            prepare(path, self.tasks, "parity", self.root)
        with self.assertRaisesRegex(ValueError, "sanity"):
            prepare(Path(ARCHIVE), self.tasks, "sanity", self.root)
        raw = path.read_bytes()
        self.addCleanup(path.write_bytes, raw)
        path.write_text("[]")
        with self.assertRaisesRegex(ValueError, "Prompt mismatch"):
            prepare(Path(ARCHIVE), self.tasks, "parity", self.root)

    async def test_actual_episode_recovers_from_invalid_measurements(self):
        cases = prepare(Path(ARCHIVE), self.tasks, "parity", self.root)
        output = self.root / "results.jsonl"
        answers = {f"{i:04b}": 0.5 for i in range(16)}
        responses = [
            reply(
                ("observe_many", {"masks": ["bad"]}),
                ("observe_many", {"masks": ["0001", "0001"]}),
            ),
            reply(("submit_diagnosis", {"predictions_json": json.dumps(answers)})),
            reply(),
            reply(),
        ]
        with patch("whatworkedbench.parity.complete", side_effect=responses) as request:
            await run_round(self.root, cases, "parity", "fixture", output)
        self.assertEqual(request.await_count, 4)
        history = request.await_args_list[1].kwargs["messages"]
        rejected, accepted = [json.loads(m["content"]) for m in history[-2:]]
        self.assertIn("error", rejected)
        self.assertEqual(rejected["credits_remaining"], 8)
        self.assertEqual(accepted["credits_remaining"], 7)
        self.assertEqual(rejected["calculations_remaining"], 20)
        self.assertLessEqual(accepted["remaining"], rejected["remaining"])
        self.assertNotIn("measurement_limit", accepted)
        rows = list(map(json.loads, output.read_text().splitlines()))
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["status"], "submitted")
        self.assertEqual(rows[0]["credits_remaining"], 7)
        self.assertTrue(rows[0]["tools"][0]["rejected"])
        self.assertNotIn("prediction_table", rows[0]["metrics"])
        for row in rows[1:]:
            self.assertEqual(row["status"], "no_submission")
            self.assertEqual(row["metrics"]["effect_recovery"], 0)
        with self.assertRaises(FileExistsError):
            await run_round(self.root, cases, "parity", "fixture", output)
