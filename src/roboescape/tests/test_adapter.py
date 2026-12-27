"""Run with python -m unittest discover -s tests in the adapter environment."""

import asyncio
import errno
import hashlib
import json
import os
import runpy
import sys
import tempfile
import tomllib
import types
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import Mock, patch

from roboescape.adapter import SHELL_GUIDE, RoboEscapeAdapter, selected
from roboescape.budget import BudgetStop, Ledger
from roboescape.controller import SCHEMAS, drive, motor_task, packet, tool_result
from roboescape.recovery import check_ledger, missing_levels


class AdapterTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def test_recovery_keeps_zero_and_completed_results(self):
        levels = [row["id"] for row in selected("parity")]
        out = self.root / "r1/original"
        for level in levels[:3]:
            folder = out / level
            folder.mkdir(parents=True)
            (folder / "result.json").write_text(
                json.dumps({"level": level, "escape": 0, "progress": 0.25})
            )
        partial = out / levels[3]
        partial.mkdir()
        (partial / "trace.jsonl").write_text("incomplete")
        with self.assertRaisesRegex(ValueError, "archive"):
            missing_levels(out)
        archive = out.parent / "invalid-2314"
        partial.rename(archive)
        self.assertEqual(missing_levels(out), levels[3:])
        self.assertEqual((archive / "trace.jsonl").read_text(), "incomplete")
        self.assertEqual(len(list(out.glob("*/result.json"))), 3)

    def test_recovery_requires_one_consistent_harbor_trial(self):
        levels = [row["id"] for row in selected("parity")]
        out = self.root / "pilot/harbor"
        trial = out / levels[1] / "trial"
        (trial / "verifier").mkdir(parents=True)
        result = {
            "task_name": "fudancvl/roboescape-" + levels[1],
            "reward_valid": True,
            "verifier_result": {"rewards": {"reward": 0}},
        }
        (trial / "result.json").write_text(json.dumps(result))
        metrics = trial / "verifier/metrics.json"
        metrics.write_text('{"escape":0,"progress":0}')
        self.assertEqual(missing_levels(out), levels[:1] + levels[2:])
        metrics.write_text('{"escape":1,"progress":1}')
        with self.assertRaises(ValueError):
            missing_levels(out)
        metrics.write_text('{"escape":0,"progress":0}')
        result["exception_info"] = {"exception_type": "TimeoutError"}
        (trial / "result.json").write_text(json.dumps(result))
        with self.assertRaises(ValueError):
            missing_levels(out)
        (trial.parent / "duplicate").mkdir()
        (trial.parent / "duplicate/result.json").write_text("{}")
        with self.assertRaises(ValueError):
            missing_levels(out)

    def test_recovery_requires_existing_reconciled_ledger(self):
        db = self.root / "ledger.sqlite3"
        with self.assertRaises(FileNotFoundError):
            check_ledger(db)
        ledger = Ledger(db)
        check_ledger(db)
        ledger.reserve("interrupted")
        total = ledger.total()
        with self.assertRaises(BudgetStop):
            check_ledger(db)
        self.assertEqual(ledger.total(), total)

    def test_release(self):
        records = selected("full")
        self.assertEqual(len({r["id"] for r in records}), 100)
        self.assertEqual(len({r["sha256"] for r in records}), 100)
        self.assertEqual(
            Counter(r["tier"] for r in records),
            {label: 20 for label in ["basic", "easy", "medium", "hard", "pro"]},
        )
        self.assertEqual(
            [r["id"] for r in selected("parity")],
            [
                "gen-602-0000",
                "gen-631-0000",
                "gen-632-0000",
                "gen-608-0000",
                "gen-605-0000",
            ],
        )
        with self.assertRaises(ValueError):
            selected("unknown")

    def test_offline_template(self):
        row = selected("parity")[0].copy()
        raw = b"fixture: offline\n"
        row["sha256"] = hashlib.sha256(raw).hexdigest()
        yaml = self.root / row["path"]
        yaml.parent.mkdir(parents=True)
        yaml.write_bytes(raw)
        output = self.root / "output"
        adapter = RoboEscapeAdapter(output, self.root)
        with patch("roboescape.adapter.selected", return_value=[row]):
            (name,) = adapter.run()
            task = output / name
            config = tomllib.loads((task / "task.toml").read_text())
            self.assertEqual(config["metadata"]["level_sha256"], row["sha256"])
            self.assertEqual(config["metadata"]["robot_budget"], row["budget"])
            self.assertNotIn("allow_internet", config["environment"])
            self.assertNotIn("network_mode", config["environment"])
            self.assertEqual(config["agent"]["network_mode"], "allowlist")
            self.assertEqual(config["agent"]["allowed_hosts"], [])
            self.assertNotIn(
                "BoardController", (task / "solution/controller.sh").read_text()
            )
            self.assertEqual(
                (task / "instruction.md").read_bytes(),
                (motor_task(row["budget"]) + SHELL_GUIDE).encode(),
            )
            score = task / "tests" / "score.py"
            compile(score.read_text(), str(score), "exec")
            self.assertEqual(config["agent"]["user"], "player")
            self.assertEqual(config["verifier"]["user"], "root")
            self.assertEqual(
                config["environment"]["healthcheck"]["command"], "robot status"
            )
            env = task / "environment"
            self.assertIn("robot observe", (task / "instruction.md").read_text())
            self.assertIn("robot --reference", (task / "solution/solve.sh").read_text())
            self.assertIn("harbor_robot.py", (env / "docker-compose.yaml").read_text())
            self.assertIn(
                "robot.py /usr/local/bin/robot", (env / "Dockerfile").read_text()
            )
            digest = hashlib.sha256(
                (task / "solution/controller.sh").read_bytes()
            ).hexdigest()
            self.assertEqual(runpy.run_path(str(env / "server.py"))["DIGEST"], digest)
            with self.assertRaises(FileExistsError):
                adapter.run()
            yaml.write_bytes(raw + b"changed")
            with self.assertRaises(ValueError):
                adapter.run(overwrite=True)

    def load_template(self, name):
        template = Path(__file__).parents[1] / "src/roboescape/task-template"
        copy = self.root / Path(name).name
        copy.write_text((template / name).read_text().replace("__BUDGET__", "10"))
        return runpy.run_path(str(copy))

    def test_robot_request_deadline(self):
        read = self.load_template("environment/server.py")["read_packet"]
        client = Mock()
        client.recv.side_effect = [b"{", b"}\n"]
        self.assertEqual(read(client), b"{}")
        client.recv.side_effect = [b"{", b""]
        with self.assertRaises(ValueError):
            read(client)
        client.recv.side_effect = [b"x" * 8192]
        with self.assertRaises(ValueError):
            read(client)
        client.recv.side_effect = [b"{", b" ", b"}\n"]
        with (
            patch("time.monotonic", side_effect=[0, 1, 6, 11]),
            self.assertRaises(TimeoutError),
        ):
            read(client, timeout=10)

    def test_old_kernel_reaps_only_the_player(self):
        analysis = types.SimpleNamespace(
            progress=None, solve=None, load_atoms=None, load_level=None, ATOMS=None
        )
        with patch.dict(sys.modules, {"scripts.analyze": analysis}):
            stop = self.load_template("tests/score.py")["stop_player"]
        processes = []
        for pid, uid, owner, state in [
            (21, 61001, 61001, "S"),
            (22, 61002, 61002, "S"),
            (23, 61001, 0, "S"),
            (24, 61001, 0, "Z"),
            (25, 61002, 61001, "S"),
            (26, 0, 0, "S"),
        ]:
            proc = Mock()
            proc.name = str(pid)
            proc.stat.return_value.st_uid = owner
            proc.status = f"Uid:\t{uid}\t{uid}\t{uid}\t{uid}\nState:\t{state}\n"
            proc.__truediv__ = Mock(return_value=Mock())
            proc.__truediv__.return_value.read_text.return_value = proc.status
            processes.append(proc)
        with (
            patch("os.geteuid", return_value=0, create=True),
            patch.object(Path, "glob", side_effect=[processes, []]),
            patch(
                "os.pidfd_open",
                side_effect=OSError(errno.ENOSYS, "unsupported"),
                create=True,
            ),
            patch("signal.pidfd_send_signal", create=True) as send,
            patch("signal.SIGKILL", 9, create=True),
            patch("os.kill") as kill,
            patch("subprocess.run") as invoke,
        ):
            stop(61001)
        invoke.assert_called_once()
        self.assertEqual(invoke.call_args.args[0][5:], ["21", "23"])
        options = invoke.call_args.kwargs
        self.assertEqual((options["user"], options["group"]), (61001, 61001))
        self.assertEqual(options["extra_groups"], [])
        self.assertEqual(options["env"], {})
        self.assertGreater(options["timeout"], 0)
        kill.assert_not_called()
        send.assert_not_called()

    def test_legacy_sender_rejects_privileged_and_group_targets(self):
        analysis = types.SimpleNamespace(
            progress=None, solve=None, load_atoms=None, load_level=None, ATOMS=None
        )
        with patch.dict(sys.modules, {"scripts.analyze": analysis}):
            send = self.load_template("tests/score.py")["signal_legacy_players"]
        with patch("subprocess.run") as invoke:
            for uid, pid in [(0, 21), (61001, -5), (61001, 0), (61001, 1)]:
                with self.subTest(uid=uid, pid=pid), self.assertRaises(ValueError):
                    send(uid, [pid], 2)
            invoke.assert_not_called()

    def test_legacy_sender_failure_prevents_verification(self):
        analysis = types.SimpleNamespace(
            progress=None, solve=None, load_atoms=None, load_level=None, ATOMS=None
        )
        with patch.dict(sys.modules, {"scripts.analyze": analysis}):
            send = self.load_template("tests/score.py")["signal_legacy_players"]
        with (
            patch("subprocess.run", side_effect=PermissionError),
            self.assertRaises(PermissionError),
        ):
            send(61001, [21], 2)

    def test_pidfd_errors_other_than_enosys_propagate(self):
        analysis = types.SimpleNamespace(
            progress=None, solve=None, load_atoms=None, load_level=None, ATOMS=None
        )
        with patch.dict(sys.modules, {"scripts.analyze": analysis}):
            open_fd = self.load_template("tests/score.py")["open_player_pidfd"]
        with (
            patch("signal.pidfd_send_signal", create=True),
            patch("os.pidfd_open", create=True) as pidfd,
        ):
            pidfd.return_value = 7
            self.assertEqual(open_fd(21), 7)
            for code in (errno.EPERM, errno.EMFILE, errno.ESRCH):
                with self.subTest(code=code), self.assertRaises(OSError) as caught:
                    pidfd.side_effect = OSError(code, "pidfd error")
                    open_fd(21)
                self.assertEqual(caught.exception.errno, code)

    def test_verifier_discards_stale_files(self):
        analysis = types.SimpleNamespace(
            progress=None, solve=None, load_atoms=None, load_level=None, ATOMS=None
        )
        with patch.dict(sys.modules, {"scripts.analyze": analysis}):
            module = self.load_template("tests/score.py")
        output = self.root / "logs/verifier"
        output.mkdir(parents=True)
        for name in ("reward.txt", "reward.json", "metrics.json", ".old"):
            (output / name).write_text("stale")
        (output / "previous").mkdir()
        (output / "previous/result").touch()
        outside = self.root / "marker"
        outside.write_text("keep")
        if os.name == "posix":
            (output / "test-stdout.txt").symlink_to(outside)
            (output / "previous/link").symlink_to(self.root, target_is_directory=True)
        module["clean_output"](output)
        self.assertEqual(list(output.iterdir()), [])
        self.assertEqual(outside.read_text(), "keep")
        if os.name == "posix":
            link = self.root / "link"
            link.symlink_to(output, target_is_directory=True)
            with self.assertRaises(PermissionError):
                module["clean_output"](link)

    def test_board_controller_only_changes_reference_solution(self):
        row = next(r.copy() for r in selected("full") if r["id"] == "gen-421-0173")
        raw = b"fixture: shape-board\n"
        row["sha256"] = hashlib.sha256(raw).hexdigest()
        yaml = self.root / row["path"]
        yaml.parent.mkdir(parents=True)
        yaml.write_bytes(raw)
        output = self.root / "output"
        with patch("roboescape.adapter.selected", return_value=[row]):
            (name,) = RoboEscapeAdapter(output, self.root).run()
        task = output / name
        script = (task / "solution/controller.sh").read_text()
        self.assertIn("--only gen-421-0173 ", script)
        self.assertIn("class BoardController", script)
        code = script.split("<<'PY'\n", 1)[1].rsplit("\nPY", 1)[0]
        compile(code, "solution/controller.sh", "exec")
        self.assertNotIn("__LEVEL__", script)
        self.assertEqual(
            (task / "environment/level/gen-421-0173.yaml").read_bytes(), raw
        )
        self.assertEqual(
            (task / "instruction.md").read_bytes(),
            (motor_task(row["budget"]) + SHELL_GUIDE).encode(),
        )
        template = Path(__file__).parents[1] / "src/roboescape/task-template"
        for rel in ("tests/test.sh", "tests/score.py"):
            expected = (template / rel).read_text()
            expected = expected.replace("__LEVEL__", row["id"])
            expected = expected.replace("__SHA256__", row["sha256"])
            expected = expected.replace("__BUDGET__", str(row["budget"]))
            expected = expected.replace(
                "__CONTROLLER_SHA__", hashlib.sha256(script.encode()).hexdigest()
            )
            self.assertEqual((task / rel).read_text(), expected)

    def test_verifier_rejects_untrusted_results(self):
        row = selected("parity")[0].copy()
        raw = b"fixture: offline\n"
        row["sha256"] = hashlib.sha256(raw).hexdigest()
        yaml = self.root / row["path"]
        yaml.parent.mkdir(parents=True)
        yaml.write_bytes(raw)
        with patch("roboescape.adapter.selected", return_value=[row]):
            (name,) = RoboEscapeAdapter(self.root, self.root).run()
        task = self.root / name
        # These cases must fail before the simulator's progress code is used.
        analysis = types.SimpleNamespace(
            progress=None, solve=None, load_atoms=None, load_level=None, ATOMS=None
        )
        with patch.dict(sys.modules, {"scripts.analyze": analysis}):
            score = runpy.run_path(str(task / "tests/score.py"))["score"]
        run = self.root / "episode"
        idle = {"mode": "idle"}
        self.assertEqual(score(run, yaml, seal=idle)["escape"], 0)
        ref = run / "oracle" / (row["id"] + ".json")
        ref.parent.mkdir(parents=True)
        ref.write_text(
            json.dumps({"level": row["id"], "solved": True, "solved_at_s": 1})
        )
        for seal in (None, idle, {"mode": "play"}, {"mode": "oracle"}):
            with self.assertRaises(ValueError):
                score(run, yaml, seal=seal)
        ref.unlink()
        play = run / "play"
        play.mkdir()
        verdict = {
            "level": row["id"],
            "solved": True,
            "reached_goal_at_s": 1,
            "tipped": False,
            "tool_calls": 2,
        }
        (play / "verdict.json").write_text(json.dumps(verdict))
        (play / "actions.jsonl").write_text('{"tool":"finish"}\n')
        with self.assertRaisesRegex(ValueError, "call count"):
            score(run, yaml, seal={"mode": "play", "calls": 1, "requests": 1})
        with self.assertRaisesRegex(ValueError, "action log"):
            score(run, yaml, seal={"mode": "play", "calls": 2, "requests": 2})

    def test_service_reserves_finish_and_hides_score(self):
        template = Path(__file__).parents[1] / "src/roboescape/task-template"
        code = (
            (template / "environment/server.py").read_text().replace("__BUDGET__", "3")
        )
        path = self.root / "server.py"
        path.write_text(code)
        episode = runpy.run_path(str(path))["Episode"]
        game = episode.__new__(episode)
        game.requests = 2
        game.phase = "ready"
        game.mode = "play"
        game.session = Mock()
        game.session.execute.return_value = {"finished": True, "escaped": True}
        validator = Mock()
        validator.iter_errors.return_value = iter([])
        game.validators = {"observe": validator, "finish": validator}
        game.set_status = Mock()
        for name, args in (("observe", {}), ("finish", {"extra": 1}), ("shell", {})):
            with self.assertRaises(PermissionError):
                game.play(name, args)
        self.assertEqual(game.requests, 2)
        self.assertEqual(game.play("finish", {}), {"finished": True})
        self.assertEqual(game.requests, 3)
        game.session.close.assert_called_once()
        game.set_status.assert_called_once_with("finished")

    def running_service(self):
        server = self.load_template("environment/server.py")
        episode = server["Episode"]
        self.enterContext(
            patch.dict(episode.set_status.__globals__, RUN=self.root, PUBLIC=self.root)
        )
        game = episode.__new__(episode)
        game.mode = "play"
        game.requests = 0
        game.phase = "ready"
        game.session = Mock(calls=0)
        validator = Mock()
        validator.iter_errors.side_effect = lambda _: iter(())
        game.validators = dict.fromkeys(("base", "observe", "finish"), validator)
        return game, server["Handler"]

    def test_control_error_still_allows_sealing(self):
        game, _ = self.running_service()
        args = {"linear": 0.1, "lateral": 0, "angular": 0, "seconds": 1}
        contact = {"control_error": "Base stopped on contact."}

        def execute(tool, arguments):
            game.session.calls += 1
            return contact if tool == "base" else {"finished": True}

        game.session.execute.side_effect = execute
        self.assertEqual(game.play("base", args), contact)
        self.assertEqual((game.phase, game.requests), ("ready", 1))
        self.assertEqual(game.seal(), {"sealed": True})
        game.session.execute.assert_called_with("finish", {})
        self.assertEqual(game.phase, "sealed")
        self.assertEqual(
            json.loads((self.root / "sealed.json").read_bytes()),
            {"mode": "play", "requests": 2, "calls": 2},
        )

    def test_execute_failure_prevents_sealing(self):
        game, handler = self.running_service()
        game.session.execute.side_effect = OSError(errno.ENOSPC, "action log full")
        request = Mock()
        request.server.game = game
        request.connection.recv.return_value = b'{"tool":"observe","arguments":{}}\n'
        with patch("traceback.print_exc"):
            handler.handle(request)
        game.session.execute.assert_called_once_with("observe", {})
        request.send.assert_called_once_with({"error": "Simulator failure"})
        self.assertEqual(game.phase, "failed")
        with self.assertRaisesRegex(RuntimeError, "Incomplete simulator execution"):
            game.seal()
        self.assertFalse((self.root / "sealed.json").exists())
        game.session.close.assert_not_called()

    def test_paired_controller_uses_task_client(self):
        # Use an in-memory stand-in so the generator tests need neither Harbor nor a GPU.
        with patch.dict(
            sys.modules, {"harbor.agents.base": types.SimpleNamespace(BaseAgent=object)}
        ):
            from roboescape import agent

        commands = []
        replies = iter(
            [
                {"phase": "idle", "budget": 2},
                {"phase": "starting"},
                {"phase": "ready"},
                {"camera_order": ["left", "right", "wrist"]},
                {"finished": True},
                {"phase": "finished"},
                {"tool_calls": 2},
            ]
        )

        async def execute(command, timeout_sec):
            commands.append(command)
            return types.SimpleNamespace(
                return_code=0, stdout=json.dumps(next(replies))
            )

        def fake_drive(trial, prompt, budget, dispatch, folder):
            self.assertEqual(prompt, motor_task(2))
            self.assertEqual(budget, 2)
            dispatch(packet("observe", {}))
            dispatch(packet("finish", {}))
            (folder / "trace.jsonl").write_text("")
            return 2, 0

        ctx = types.SimpleNamespace()
        runner = types.SimpleNamespace(logs_dir=self.root, session_id="offline")
        env = types.SimpleNamespace(exec=execute)
        with patch.object(agent, "Shell"), patch.object(agent, "drive", fake_drive):
            asyncio.run(agent.Sol.run(runner, motor_task(2) + SHELL_GUIDE, env, ctx))
        self.assertEqual(ctx.metadata["robot_calls"], 2)
        self.assertTrue(all(cmd.startswith("robot ") for cmd in commands))
        self.assertTrue(commands[3].startswith("robot --raw observe "))
        self.assertTrue(commands[4].startswith("robot --raw finish "))

    def test_no_privileged_tool(self):
        self.assertEqual(
            [s["name"] for s in SCHEMAS],
            ["observe", "base", "arm", "gripper", "wait", "finish", "shell"],
        )
        with self.assertRaises(ValueError):
            packet("oracle", {})
        self.assertNotIn(
            "escaped", str(tool_result({"finished": True, "escaped": True}))
        )
        with self.assertRaises(ValueError):
            tool_result({"image": "ABC", "camera_order": ["unexpected"]})

    def test_controller(self):
        steps = iter(["observe", "shell", "wait"])
        calls = []

        def request(trial, history, tools):
            name = next(steps)
            self.assertEqual(history[1]["content"], motor_task(3))
            return {
                "id": name,
                "model": "gpt-6.2-sol",
                "usage": {"input_tokens": 1200},
                "output": [
                    {
                        "type": "function_call",
                        "call_id": name,
                        "name": name,
                        "arguments": "{}",
                    }
                ],
            }

        def robot(item):
            calls.append(item["tool"])
            return {}

        self.assertEqual(
            drive("offline", motor_task(3), 3, robot, self.root, request), (3, 1)
        )
        self.assertEqual(calls, ["observe", "shell", "wait", "finish"])
        trace = (self.root / "trace.jsonl").read_bytes().splitlines()
        self.assertEqual(json.loads(trace[-1])["termination"], "tool_budget")

    def test_unknown_cost_blocks_another_request(self):
        ledger = Ledger(self.root / "test.sqlite3")
        idx = ledger.reserve("offline")
        with self.assertRaises(BudgetStop):
            ledger.reserve("concurrent")
        ledger.settle(idx, {"input_tokens": 100, "output_tokens": 1}, "sample")
        self.assertLess(ledger.total(), 0.001)
        with self.assertRaises(BudgetStop):
            ledger.settle(idx, {"input_tokens": 100, "output_tokens": 1}, "duplicate")


if __name__ == "__main__":
    unittest.main()
