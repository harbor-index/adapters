import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import threading
import unittest
from unittest.mock import patch

from agenteval_games.adapter import DATA
from agenteval_games.native_policy import (
    ChatCompletionsClient,
    ModelSettings,
    ProtocolError,
    new_report,
    run_episode,
)
from agenteval_games.runtime.engine import Session, reference_actions

SCRIPTS = Path(__file__).parents[1] / "scripts"


def load(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / (name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ParityToolTests(unittest.TestCase):
    def test_original_rejects_duplicate_trials_regardless_of_order(self):
        compare = load("parity_compare")
        task = "agenteval-maze-00"
        with tempfile.TemporaryDirectory() as out:
            path = Path(out) / "original.json"
            for rewards in ([0, 1], [1, 0], [1, 1]):
                report = {
                    "status": "completed",
                    "selected_task_ids": [task],
                    "episodes": [
                        {"task_id": task, "reward": reward, "status": "completed"}
                        for reward in rewards
                    ],
                }
                path.write_text(json.dumps(report))
                with self.assertRaisesRegex(
                    ValueError, "more than one trial for " + task
                ):
                    compare.load_original(path)

    def test_sem_overlap_and_comparison(self):
        compare = load("parity_compare")
        # The worked example in the adapter guide.
        mean, sem = compare.mean_sem([44.0, 45.5, 46.1])
        self.assertEqual(("%.1f" % mean, "%.4f" % sem), ("45.2", "0.6245"))
        self.assertTrue(compare.ranges_overlap([44.0, 46.1], [43.8, 45.6]))
        self.assertFalse(compare.ranges_overlap([1.0, 2.0], [3.0, 4.0]))
        won = {"agenteval-maze-00": 1.0, "agenteval-wordle-00": 1.0}
        lost = {"agenteval-maze-00": 1.0, "agenteval-wordle-00": 0.0}
        result = compare.compare([won, won], [won, lost])
        rows = {row["subset"]: row for row in result["metrics"]}
        self.assertEqual(rows["all"]["harbor_runs"], [100.0, 50.0])
        self.assertEqual(rows["all"]["harbor"], "75.00 ± 25.00")
        self.assertEqual(rows["wordle"]["original"], "100.00 ± 0.00")
        self.assertTrue(rows["all"]["ranges_overlap"])
        self.assertEqual(
            list(result["tasks_with_differing_rewards"]), ["agenteval-wordle-00"]
        )
        with self.assertRaises(ValueError):
            compare.compare([won], [{"agenteval-maze-00": 1.0}])

    def test_cross_replay_detects_a_changed_reply(self):
        replay = load("cross_replay")
        for task_id in ("agenteval-maze-03", "agenteval-wordle-07"):
            game, index = replay.task_of(task_id)
            config = {"game": game, "index": index}
            session = Session(config, DATA)
            attempts = [
                {"action": action, "result": session.step(action)}
                for action in reference_actions(config, DATA)
            ]
            episode = {
                "status": "completed",
                "initial": session.initial,
                "attempts": json.loads(json.dumps(attempts)),
            }
            actions, states = replay.recorded(episode)
            replayed = replay.through_adapter(task_id, actions)
            self.assertEqual(replay.differences(task_id, states, replayed), [])
            actions[0] = "Action: not a real action"
            changed = replay.through_adapter(task_id, actions)
            self.assertTrue(replay.differences(task_id, states, changed))


class BridgeTests(unittest.IsolatedAsyncioTestCase):
    def test_wrong_codex_version_prevents_startup(self):
        bridge = load("codex_chat_bridge")
        with (
            patch.object(subprocess, "check_output", return_value="codex-cli 0.1.0"),
            self.assertRaisesRegex(RuntimeError, "Expected codex-cli 0.171.0"),
        ):
            bridge.Bridge(("127.0.0.1", 0), None, "medium", "unused", 5, 1)

    async def test_identical_calls_and_a_timeout_have_distinct_shared_ids(self):
        bridge = load("codex_chat_bridge")
        settings = ModelSettings("test-model", None, None, 5, None)
        prompts = []

        def fake_codex(command, **kwargs):
            prompts.append(command[-1])
            if len(prompts) == 3:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            Path(command[command.index("-o") + 1]).write_text("Action: move down")
            return subprocess.CompletedProcess(command, 0, stdout="")

        with (
            tempfile.TemporaryDirectory() as out,
            patch.object(subprocess, "check_output", return_value="codex-cli 0.171.0"),
            patch.object(subprocess, "run", side_effect=fake_codex),
            bridge.Bridge(
                ("127.0.0.1", 0), None, "medium", Path(out) / "calls", 5, 1
            ) as server,
        ):
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                client = ChatCompletionsClient(
                    settings, f"http://127.0.0.1:{server.server_port}/v1", "test-key"
                )
                ids = []
                for side in ("original", "harbor", "timeout"):
                    session = Session({"game": "maze", "index": 18}, DATA)
                    report = new_report(settings, side)

                    async def step(action, session=session):
                        return session.step(action)

                    episode = run_episode(
                        game="maze",
                        initial=session.initial,
                        complete=client.complete,
                        step=step,
                        report=report,
                    )
                    if side == "timeout":
                        with self.assertRaises(ProtocolError):
                            await episode
                        self.assertNotIn("reward", report)
                    else:
                        await episode
                        self.assertEqual(report["reward"], 1)
                    ids.append(report["attempts"][0]["call_id"])
            finally:
                server.shutdown()
                thread.join()
            rows = [
                json.loads(line) for line in server.log_path.read_text().splitlines()
            ]
            self.assertEqual([row["call_id"] for row in rows], ids)
            self.assertEqual(len(set(ids)), 3)
            self.assertEqual(len(set(prompts)), 1)
            self.assertEqual(rows[-1]["failure"], "TimeoutExpired")
            self.assertTrue(all(row["codex_version"] == "0.171.0" for row in rows))


if __name__ == "__main__":
    unittest.main()
