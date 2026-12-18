"""Offline input, failure, deadline and complete-denominator regression tests."""
from contextlib import contextmanager
from copy import deepcopy
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from stabletoolbench.accounting import summarize
from stabletoolbench.adapter import TASKS, TEMPLATE, definitions
from stabletoolbench.parity import ToolIO, run_trial
from stabletoolbench.runtime import (Budget, BoundedRequests, COLLECT_TIMEOUT_SEC,
    InfrastructureFailure, MODEL_TIMEOUT_SEC, TOOL_TIMEOUT_SEC, TRIAL_TIMEOUT_SEC,
    cli_deadline, guarded_step, input_error)
from test_parity import FakeNative, ScriptedModel, broker_type, message


class RuntimeTests(unittest.TestCase):
    def test_bad_arguments_are_observations_without_calling_simulator(self):
        for arguments in ("[1]", "null", '"text"', "1", "{broken"):
            with self.subTest(arguments=arguments):
                environment = FakeNative()
                native = guarded_step(environment, "work", arguments, Budget())
                broker = broker_type()({"query_id": 608, "query": "test"}, FakeNative())
                adapted = broker.call("work", arguments)
                self.assertEqual(native, (adapted["observation"], adapted["code"]))
                self.assertEqual(native[1], 2)
                self.assertEqual(environment.calls, [])
                self.assertEqual(broker.env.calls, [])
                self.assertIsNone(broker.snapshot()["infrastructure_failure"])

    def test_size_guard_checks_actual_relay_envelope(self):
        arguments = json.dumps({"long": "x" * 17000})
        self.assertIsNone(input_error(arguments))  # No arbitrary 16 KiB per-argument cutoff.
        client = BoundedRequests(Budget())
        client.requests = Mock()
        result = client.post("https://example.invalid/virtual", json={"tool_input": "x" * 65536})
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["error"], "Message error...")
        client.requests.post.assert_not_called()

    def test_http_status_12_is_scored_observation(self):
        native = guarded_step(FakeNative(), "transport_error", "{}", Budget())
        broker = broker_type()({"query_id": 608, "query": "test"}, FakeNative())
        adapted = broker.call("transport_error", "{}")
        self.assertEqual(native, (adapted["observation"], adapted["code"]))
        self.assertEqual(native[1], 12)
        self.assertIsNone(broker.snapshot()["infrastructure_failure"])

    def test_only_trusted_relay_can_report_transport_failure_header(self):
        import requests
        for url, trusted in (("http://127.0.0.1:18180/virtual", True),
                             ("https://example.invalid/virtual", False)):
            with self.subTest(url=url):
                response = Mock(status_code=502, headers={"X-STB-Simulator-Failure": "simulator_transport"})
                response.iter_content.return_value = [b'{}']
                response.__enter__ = Mock(return_value=response)
                response.__exit__ = Mock(return_value=False)
                client = BoundedRequests(Budget())
                with patch.object(requests, "post", return_value=response):
                    if trusted:
                        with self.assertRaisesRegex(InfrastructureFailure, "simulator_transport"):
                            client.post(url, json={})
                    else:
                        self.assertEqual(client.post(url, json={}).status_code, 502)

    def test_request_timeout_uses_remaining_budget(self):
        import requests
        client = BoundedRequests(Budget(seconds=0.5))
        with patch.object(requests, "post", side_effect=requests.exceptions.Timeout) as request:
            with self.assertRaisesRegex(InfrastructureFailure, "simulator_timeout"):
                client.post("https://example.invalid/virtual", json={})
            self.assertLessEqual(request.call_args.kwargs["timeout"], 0.5)

    def test_original_cli_has_absolute_deadline(self):
        with self.assertRaisesRegex(InfrastructureFailure, "trial_timeout"):
            with cli_deadline(Budget(seconds=0.03)):
                time.sleep(0.2)

    def test_snapshot_remains_available_during_blocked_tool(self):
        entered, release = threading.Event(), threading.Event()

        class BlockingNative(FakeNative):
            def step(self, **kwargs):
                entered.set()
                release.wait(2)
                return super().step(**kwargs)

        broker = broker_type()({"query_id": 608, "query": "test"}, BlockingNative())
        worker = threading.Thread(target=broker.call, args=("work", "{}"))
        worker.start()
        try:
            self.assertTrue(entered.wait(1))
            snapshot = broker.snapshot()
            self.assertEqual(snapshot["infrastructure_failure"], "tool_turn_in_progress")
            self.assertEqual(snapshot["raw"]["trys"][0]["chain"], [])
        finally:
            release.set()
            worker.join(3)
        self.assertFalse(worker.is_alive())
        self.assertIsNone(broker.snapshot()["infrastructure_failure"])

    def test_collector_honors_trusted_controller_failure(self):
        with tempfile.TemporaryDirectory() as directory:
            trace = Path(directory) / "answer.json"
            (trace.parent / "controller.json").write_text(json.dumps({
                "query_id": 608, "execution_status": "infrastructure_failure", "failure_kind": "provider_request"}))
            snapshot = {"query_id": 608, "raw": {}, "infrastructure_failure": None}
            opener = Mock(return_value=io.BytesIO(json.dumps(snapshot).encode()))
            namespace = {"json": json, "os": os, "Path": Path, "urlopen": opener,
                         "COLLECT_TIMEOUT_SEC": COLLECT_TIMEOUT_SEC}
            source = (TEMPLATE / "environment/broker/collect.py").read_text()
            exec(definitions(source, ["collect"]), namespace)
            with patch.dict(os.environ, {"STB_TRACE_PATH": str(trace)}):
                namespace["collect"]()
            self.assertEqual(json.loads(trace.read_text())["infrastructure_failure"], "provider_request")
            self.assertEqual(opener.call_args.kwargs["timeout"], COLLECT_TIMEOUT_SEC)

    def test_provider_failures_have_same_host_accounting(self):
        class FailedModel(ScriptedModel):
            def parse(self, **kwargs):
                self.calls += 1
                raise InfrastructureFailure("provider_request")

        with tempfile.TemporaryDirectory() as directory:
            records = []
            for side in ("original", "harbor"):
                broker = broker_type()({"query_id": 608, "query": "test"}, FakeNative())
                tool_io = ToolIO({"query": "test", "task_description": "tools", "tools": []}, broker.turn)
                output = Path(directory) / side
                with self.assertRaises(InfrastructureFailure):
                    run_trial(Path(os.environ["STB_UPSTREAM_DIR"]), FailedModel([]), tool_io, output, side, 608)
                records.append(json.loads((output / "run.json").read_text()))
            for record in records:
                self.assertEqual(record["execution_status"], "infrastructure_failure")
                self.assertEqual(record["failure_kind"], "provider_request")
                self.assertEqual(record["model_calls"], 1)
                self.assertFalse(record["counts_complete"])
                self.assertEqual(record["budgets_sec"], {"trial": TRIAL_TIMEOUT_SEC,
                                                       "model": MODEL_TIMEOUT_SEC, "simulator": TOOL_TIMEOUT_SEC})


class AccountingTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.plan = []
        for side in ("original", "harbor"):
            for query_id in TASKS:
                stem = f"{side}-{query_id}"
                record = {"side": side, "query_id": query_id, "execution_status": "completed",
                          "attempt_id": stem,
                          "counts_complete": True, "upstream_revision": "fixture", "algorithm_sha256": "fixture",
                          "method": "CoT@1", "chain_depth_limit": 50, "model": "offline-fixture",
                          "decoding": {}, "budgets_sec": {"trial": 870, "model": 60, "simulator": 110}}
                (self.root / f"{stem}.json").write_text(json.dumps(record))
                (self.root / stem).mkdir()
                (self.root / stem / "details.json").write_text(json.dumps({
                    "query_id": query_id, "attempt_id": stem, "reward": 1.0, "judge_model": "offline-fixture"}))
                self.plan.append({"side": side, "run": "sanity", "query_id": query_id,
                                  "record": f"{stem}.json", "details": f"{stem}/details.json"})

    def tearDown(self):
        self.temporary.cleanup()

    def test_agent_failure_remains_in_five_task_denominator(self):
        for side in ("original", "harbor"):
            path = self.root / f"{side}-608" / "details.json"
            details = json.loads(path.read_text())
            details["reward"] = 0.0
            path.write_text(json.dumps(details))
        summary = summarize(self.plan, self.root)
        self.assertTrue(summary["complete"])
        self.assertEqual(summary["attempted"], 10)
        self.assertEqual(summary["scored"], 10)
        self.assertEqual([r["mean"] for r in summary["runs"]], [0.8, 0.8])

    def test_provider_failure_reward_is_ignored_symmetrically(self):
        for side in ("original", "harbor"):
            path = self.root / f"{side}-608.json"
            record = json.loads(path.read_text())
            record.update(execution_status="infrastructure_failure", failure_kind="provider_request", counts_complete=False)
            path.write_text(json.dumps(record))
        summary = summarize(self.plan, self.root)
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["attempted"], 10)
        self.assertEqual(summary["scored"], 8)
        self.assertTrue(all(r["mean"] is None and r["unscored"] == 1 for r in summary["runs"]))

    def test_missing_attempt_prevents_complete_mean(self):
        (self.root / "harbor-608.json").unlink()
        summary = summarize(self.plan, self.root)
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["attempted"], 9)
        self.assertIsNone(next(r for r in summary["runs"] if r["side"] == "harbor")["mean"])

    def test_plan_requires_all_five_on_both_sides(self):
        with self.assertRaises(ValueError):
            summarize(self.plan[:-1], self.root)

    def test_old_reward_does_not_score_new_attempt(self):
        path = self.root / "harbor-608/details.json"
        path.write_text(json.dumps({"query_id": 608, "attempt_id": "different-attempt"}))
        summary = summarize(self.plan, self.root)
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["scored"], 9)

    def test_nonobject_details_is_reported_without_aborting(self):
        (self.root / "harbor-608/details.json").write_text("[]")
        summary = summarize(self.plan, self.root)
        self.assertFalse(summary["complete"])
        self.assertEqual(summary["scored"], 9)


if __name__ == "__main__":
    unittest.main()
