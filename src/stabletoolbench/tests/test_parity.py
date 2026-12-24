"""Offline scripted responses exercise real pinned CoT@1 and answer conversion."""
from copy import deepcopy
from contextlib import contextmanager
import json
import os
from pathlib import Path
import random
import threading
import time
from tempfile import TemporaryDirectory
import unittest

from stabletoolbench.adapter import TEMPLATE, definitions, upstream_text
from stabletoolbench.parity import ToolIO, load_chain, run_trial
from stabletoolbench.runtime import Budget, InfrastructureFailure, bind_requests, failure_kind, guarded_step


def broker_type(controller=None):
    namespace = {key: globals()[key] for key in (
        "json", "deepcopy", "contextmanager", "threading", "time", "Path", "Budget",
        "InfrastructureFailure", "bind_requests", "failure_kind", "guarded_step")}
    if controller is not None:
        namespace["Path"] = lambda name: controller if name == "/stb-trace/controller.json" else Path(name)
    exec(definitions((TEMPLATE / "environment/broker/broker.py").read_text(), ["Trial"]), namespace)
    return namespace["Trial"]


def message(names=("work",), content=None):
    return {"role": "assistant", "content": content, "tool_calls": [
        {"id": f"call_{i}", "type": "function", "function": {
            "name": name, "arguments": json.dumps({"return_type":
                "give_up_and_restart" if name == "give_up" else "give_answer",
                "final_answer": "offline answer"}) if name in ("Finish", "give_up") else "{}"}}
        for i, name in enumerate(names)]}


class ScriptedModel:
    model = "offline-scripted"
    settings = {"fixture": True}

    def __init__(self, messages):
        self.responses = deepcopy(messages)
        self.calls = 0
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}

    def change_messages(self, messages):
        pass

    def parse(self, **kwargs):
        self.calls += 1
        if not self.responses:
            raise AssertionError("Driver requested a model turn after its expected stopping point")
        return self.responses.pop(0), 0, 0


class FakeNative:
    task_description = "Offline test tools"
    input_description = "Offline test query"
    functions = []

    def __init__(self):
        self.success = 0
        self.calls = []

    def __deepcopy__(self, memo):
        other = FakeNative()
        other.success = self.success
        other.calls = self.calls
        return other

    def step(self, action_name, action_input):
        self.calls.append(action_name)
        if action_name == "Finish":
            self.success = 1
            return "finished", 3
        if action_name == "give_up":
            return "giving up", 4
        if action_name == "transport_error":
            return "transport failure", 12
        if action_name == "infrastructure_error":
            raise InfrastructureFailure("simulator_transport")
        return "observation", 0

    def check_success(self):
        return self.success

    def to_json(self):
        return {}


class ParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.repo = Path(os.environ["STB_UPSTREAM_DIR"])
        cls.chain, _ = load_chain(cls.repo)
        # The deployed broker's imports refer to a generated native.py. Load
        # its unchanged Trial class without constructing services or a server.
        folder = TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        controller = Path(folder.name) / "controller.json"
        controller.write_text(json.dumps({"deadline_monotonic": time.monotonic() + 900}))
        cls.trial_type = broker_type(controller)
        # Use the pinned converter and graph classes, omitting UI imports.
        graph = {}
        prefix = "toolbench/tooleval/"
        exec(upstream_text(cls.repo, prefix + "evaluation/dataclass.py"), graph)
        ns = {"ExecutionGraph": graph["ExecutionGraph"], "ExecutionNode": graph["ExecutionNode"],
              "random": random}
        exec(definitions(upstream_text(cls.repo, prefix + "convert_to_answer_format.py"),
                         ["generate_init_message_node", "process_valid_data", "process_invalid_data"]), ns)
        cls.convert_ns = ns

    def convert(self, raw):
        if raw["answer_generation"]["valid_data"]:
            return self.convert_ns["process_valid_data"]("CoT@1", raw["answer_generation"])
        return self.convert_ns["process_invalid_data"]("CoT@1", raw)

    def check_sequence(self, messages, depth, calls, reason):
        # Reference: pinned algorithm directly executing the native environment.
        native = FakeNative()
        reference_model = ScriptedModel(messages)
        reference = self.chain(reference_model, native, process_id=1)
        reference.start(single_chain_max_step=50, pass_at=1, answer=1)
        expected = reference.to_json(answer=True, process=True)
        expected["answer_generation"]["query"] = native.input_description
        # Harbor seam: complete turns execute against the real broker Trial.
        broker_native = FakeNative()
        broker = self.trial_type({"query_id": 608, "query": native.input_description}, broker_native)
        io = ToolIO({"query": native.input_description, "task_description": native.task_description,
                     "tools": native.functions}, broker.turn)
        model = ScriptedModel(messages)
        with TemporaryDirectory() as directory:
            record = run_trial(self.repo, model, io, Path(directory) / "trial", "harbor", 608)
            actual = json.loads((Path(directory) / "trial/608_CoT@1.json").read_text())
            package = json.loads((Path(directory) / "trial/answer.json").read_text())
            self.assertEqual(package, {"query_id": 608, "raw": actual, "infrastructure_failure": None,
                                       "attempt_id": record["attempt_id"]})
        self.assertEqual(record["final_depth"], depth)
        self.assertEqual(record["tool_calls"], calls)
        self.assertEqual(record["model_calls"], reference_model.calls)
        self.assertEqual(record["stop_reason"], reason)
        self.assertEqual(native.calls, broker_native.calls)
        self.assertEqual(actual["answer_generation"], expected["answer_generation"])
        self.assertEqual(self.convert(broker.snapshot()["raw"]), self.convert(expected))

    def test_exact_depth_50_is_25_tool_calls(self):
        self.check_sequence([message()] * 25 + [message(("Finish",))], 50, 25, "max_depth")

    def test_thought_and_empty_string_count_as_nodes(self):
        for content in ("offline thought", ""):
            with self.subTest(content=content):
                self.check_sequence([message(content=content)] * 17, 51, 17, "max_depth")

    def test_batch_crosses_limit_without_preemptive_truncation(self):
        self.check_sequence([message()] * 24 + [message(("work",) * 3)], 54, 27, "max_depth")

    def test_finish_at_and_beyond_limit(self):
        for final in (("Finish",), ("work", "Finish"), ("Finish", "work")):
            with self.subTest(final=final):
                self.check_sequence([message()] * 24 + [message(final)],
                                    48 + 2 * len(final), 24 + len(final), "terminal")

    def test_give_up_position_in_batch(self):
        self.check_sequence([message(("give_up",))], 2, 1, "finish_give_up")
        self.check_sequence([message(("give_up", "work")), message(("Finish",))], 6, 3, "terminal")
        self.check_sequence([message(("Finish", "give_up"))], 4, 2, "finish_give_up")

    def test_thought_only_boundary(self):
        self.check_sequence([message((), "offline thought")] * 50, 50, 0, "max_depth")

    def test_cli_cannot_inject_assistant_turns(self):
        broker = broker_type()({"query_id": 1073, "query": "test"}, FakeNative())
        before = broker.snapshot()
        finish = message(("Finish",))
        for request in (dict(finish, function_call=None), finish):
            with self.assertRaisesRegex(ValueError, "paired controller"):
                broker.turn(request)
            self.assertEqual(broker.snapshot(), before)
            self.assertFalse(broker.closed)
            self.assertEqual(broker.env.calls, [])
        self.assertEqual(broker.call("Finish", "{}")["code"], 3)
        self.assertTrue(broker.snapshot()["raw"]["answer_generation"]["valid_data"])

    def test_paired_finish_with_null_legacy_field_is_convertible(self):
        native = FakeNative()
        broker = self.trial_type({"query_id": 1073, "query": native.input_description}, native)
        io = ToolIO({"query": native.input_description, "task_description": native.task_description,
                     "tools": native.functions}, broker.turn)
        model = ScriptedModel([dict(message(("Finish",)), function_call=None)])
        with TemporaryDirectory() as directory:
            output = Path(directory) / "trial"
            run_trial(self.repo, model, io, output, "harbor", 1073)
            raw = json.loads((output / "answer.json").read_text())["raw"]
        self.assertTrue(broker.controlled)
        self.assertTrue(raw["answer_generation"]["valid_data"])
        self.assertEqual(self.convert(broker.snapshot()["raw"]), self.convert(raw))

    def test_cli_stays_closed_after_finish(self):
        broker = broker_type()({"query_id": 608, "query": "test"}, FakeNative())
        broker.call("Finish", "{}")
        with self.assertRaises(ValueError):
            broker.call("work", "{}")

    def test_invalid_batch_has_no_partial_execution(self):
        env = FakeNative()
        broker = self.trial_type({"query_id": 608, "query": "test"}, env)
        invalid = message(("work", "work"))
        invalid["tool_calls"][1]["function"]["arguments"] = {}
        with self.assertRaisesRegex(ValueError, "Invalid tool call"):
            broker.turn(invalid)
        self.assertEqual(env.calls, [])

    def test_transport_failure_stays_unscoreable(self):
        broker = self.trial_type({"query_id": 608, "query": "test"}, FakeNative())
        with self.assertRaises(RuntimeError):
            broker.turn(message(("work", "infrastructure_error")))
        self.assertIsNotNone(broker.snapshot()["infrastructure_failure"])
        with self.assertRaises(ValueError):
            broker.turn(message())

    def test_failed_batch_does_not_report_zero_executed_calls(self):
        broker = self.trial_type({"query_id": 608, "query": "test"}, FakeNative())
        io = ToolIO({"query": "test", "task_description": "tools", "tools": []}, broker.turn)
        with TemporaryDirectory() as directory:
            output = Path(directory) / "trial"
            with self.assertRaises(RuntimeError):
                run_trial(self.repo, ScriptedModel([message(("work", "infrastructure_error"))]),
                          io, output, "harbor", 608)
            record = json.loads((output / "run.json").read_text())
            self.assertEqual(record["stop_reason"], "execution_error")
            self.assertIsNone(record["tool_calls"])
            self.assertFalse(record["counts_complete"])
            self.assertEqual(record["requested_tool_calls"], 2)
            self.assertEqual(record["model_calls"], 1)


if __name__ == "__main__":
    unittest.main()
