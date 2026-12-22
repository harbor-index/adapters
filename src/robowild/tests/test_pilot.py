import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from robowild.adapter import RoboWildAdapter, TASK, TEMPLATE

sys.path.insert(0, str(TEMPLATE / "tests"))
import pilot


class TestPilot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def prepare_workspace(self):
        pilot.save(self.root / "latest_observation.json", {"sequence": 0})
        cwd = patch.object(pilot.Path, "cwd", return_value=self.root)
        cwd.start()
        self.addCleanup(cwd.stop)

    def test_simulator_requires_explicit_license(self):
        with patch.dict(pilot.os.environ, {}, clear=True):
            for value in (None, "NO", "yes"):
                if value:
                    pilot.os.environ["OMNI_KIT_ACCEPT_EULA"] = value
                with self.assertRaisesRegex(RuntimeError, "license"):
                    pilot.launch("smoke", self.root, None)
            pilot.os.environ["OMNI_KIT_ACCEPT_EULA"] = "YES"
            pilot.check_license()

    def test_asset_pin(self):
        pin = (TEMPLATE / "tests/asset-revision").read_text().strip()
        marker = self.root / "revision"
        marker.write_text(pin)
        self.assertEqual(pilot.asset_revision(self.root / "assets"), pin)
        marker.write_text("incorrect")
        with self.assertRaises(ValueError):
            pilot.asset_revision(self.root / "assets")

        assets = self.root / "assets"
        (assets / ".git").mkdir(parents=True)
        with patch.object(pilot.subprocess, "check_output", return_value=pin):
            self.assertEqual(pilot.asset_revision(assets), pin)

    def test_single_task(self):
        adapter = RoboWildAdapter(self.root, task_ids=["01-01"])
        adapter.run()
        self.assertEqual(list(self.root.iterdir()), [self.root / TASK])
        with self.assertRaises(FileExistsError):
            adapter.run()
        with self.assertRaises(ValueError):
            RoboWildAdapter(self.root, task_ids=["unknown-task"]).run()
        self.assertTrue((self.root / TASK / "solution/trajectory.json").is_file())

    def test_oracle_isolation(self):
        batch = [[0.0] * 25]
        source = self.root / "candidate.json"
        pilot.save(source, dict(spec=pilot.SPEC, batches=[batch]))
        RoboWildAdapter(self.root, task_ids=[TASK], trajectory=source).run()
        task = self.root / TASK
        self.assertEqual(
            (task / "solution/trajectory.json").read_bytes(), source.read_bytes()
        )
        for name in ("calibration.json", "plan.py", "offline"):
            self.assertFalse(list(task.rglob(name)))
        self.assertFalse(list((task / "environment").rglob("trajectory.json")))

    def test_setup_selects_trusted_dexmate_task_and_limit(self):
        setup = self.root / "setup.json"
        setup.write_text(json.dumps({"task": "27-05", "robot": "Dexmate", "limit": 2}))
        spec, limit = pilot.load_setup(setup)
        self.assertEqual(spec["task"], "27-05")
        self.assertEqual(spec["robot"], "Dexmate")
        self.assertEqual(spec["mode"], "joint_position")
        self.assertEqual(limit, 2)
        candidate = {"spec": spec, "batches": [[[0.0] * 25], [[0.0] * 25]]}
        self.assertEqual(len(pilot.validate(candidate, spec, limit)), 2)
        with self.assertRaises(ValueError):
            pilot.validate({**candidate, "spec": pilot.DEFAULT_SPEC}, spec, limit)
        with self.assertRaisesRegex(ValueError, "Expected 1–2"):
            pilot.validate({"spec": spec, "batches": candidate["batches"] * 2}, spec, limit)

    def test_robot_specific_action_widths_and_modes(self):
        cases = (
            ("Dexmate", "joint_position", 25),
            ("Aloha", "joint_position", 17),
            ("franka_mobile", "joint_position", 12),
            ("G1Dex3", "bfm", 115),
        )
        setup = self.root / "setup.json"
        for robot_type, mode, width in cases:
            setup.write_text(json.dumps({"task": "27-05", "robot": robot_type, "limit": 3}))
            spec, limit = pilot.load_setup(setup)
            self.assertEqual(spec["mode"], mode)
            candidate = {"spec": spec, "batches": [[[0.0] * width]]}
            self.assertEqual(pilot.validate(candidate, spec, limit), candidate["batches"])
            wrong_width = width + 1
            candidate["batches"] = [[[0.0] * wrong_width]]
            with self.assertRaisesRegex(ValueError, f"Expected {width} columns"):
                pilot.validate(candidate, spec, limit)

    def test_setup_falls_back_to_01_01_without_adjacent_file(self):
        spec, limit = pilot.load_setup(self.root / "missing-setup.json")
        self.assertEqual(spec, pilot.DEFAULT_SPEC)
        self.assertEqual(limit, 100)

    def test_setup_requires_supported_robot_and_positive_limit(self):
        setup = self.root / "setup.json"
        for data in (
            {"task": "27-05", "robot": "unsupported", "limit": 100},
            {"task": "../evil", "robot": "Dexmate", "limit": 100},
            {"task": "27-05", "robot": "Dexmate", "limit": True},
            {"task": "27-05", "robot": "Dexmate", "limit": 0},
        ):
            setup.write_text(json.dumps(data))
            with self.assertRaises(ValueError):
                pilot.load_setup(setup)

    def test_record_replay(self):
        self.prepare_workspace()
        robot = Mock()
        robot.get_scene_state.return_value = {}
        robot.step.return_value = dict(executed_steps=1, execution_status="completed")
        batch = [[0.25, 0.4] + [0.0] * 23]

        def request(cmd):
            pilot.save(self.root / "next.json", cmd)

        request(dict(tool="step", actions=batch))
        with patch.object(pilot.time, "sleep", lambda _: request(dict(tool="done"))):
            pilot.worker(robot, self.root, "record")
        robot.get_scene_state.assert_not_called()
        self.assertEqual(json.loads((self.root / "scene.json").read_text()), {"sequence": 0})
        second = Mock()
        second.step.return_value = robot.step.return_value
        (self.root / "finished").unlink()
        pilot.worker(second, self.root, "replay")
        second.step.assert_called_once_with(actions=batch)
        second.done.assert_called_once()
        self.assertFalse((self.root / "score.txt").exists())

    def test_done_disconnect_after_acknowledged_motion(self):
        batch = [[0.0] * 25]
        pilot.save(self.root / "trajectory.json", dict(spec=pilot.SPEC, batches=[batch]))
        robot = Mock()
        robot.step.return_value = dict(executed_steps=1, execution_status="completed")
        robot.done.side_effect = ConnectionError()
        with self.assertRaises(ConnectionError):
            pilot.worker(robot, self.root, "replay")
        self.assertTrue((self.root / "finished").exists())
        self.assertFalse((self.root / "score.txt").exists())

    def test_live_rejection_and_safety_stop(self):
        self.prepare_workspace()
        class Rejected(Exception):
            code = "invalid_argument"
            execution_started = False
            details = {"action_row": 0}

        robot = Mock()
        robot.get_scene_state.return_value = {}
        robot.step.side_effect = [
            Rejected("joint delta"), dict(executed_steps=0, execution_status="safety_stop"),
            dict(executed_steps=1, execution_status="safety_stop", scene_state={"sequence": 2}),
            dict(executed_steps=2, execution_status="completed"),
        ]
        batch = [[0] * 25, [1] * 25]
        step = dict(tool="step", actions=batch)
        replies = []
        commands = iter([step, step, step, dict(tool="done")])

        def advance(_):
            replies.append(json.loads((self.root / "response.json").read_text()))
            pilot.save(self.root / "next.json", next(commands))

        pilot.save(self.root / "next.json", step)
        with patch.object(pilot.time, "sleep", advance):
            pilot.worker(robot, self.root, "record", Rejected)
        self.assertEqual(replies[0]["rejection"]["details"]["action_row"], 0)
        self.assertEqual(replies[2]["scene_state"]["sequence"], 2)
        trajectory = json.loads((self.root / "trajectory.json").read_text())
        self.assertEqual(trajectory["batches"], [batch[:1], batch])

    def test_partial_motion(self):
        robot = Mock()
        robot.step.return_value = dict(executed_steps=0, execution_status="safety_stop")
        with self.assertRaises(RuntimeError):
            pilot.execute(robot, [[0]])

    def test_invalid_trajectory(self):
        for batches in (
            [],
            [[[True] * 25]],
            [[[float("nan")] * 25]],
            [[[0] * 22]],
            [[[0] * 25]] * 101,
        ):
            with self.assertRaises(ValueError):
                pilot.validate(dict(spec=pilot.SPEC, batches=batches))
        with self.assertRaises(ValueError):
            pilot.validate(dict(spec={**pilot.SPEC, "task": "01-02"}, batches=[[[0]]]))

    def test_empty_live_attempts(self):
        self.prepare_workspace()
        for tool in ("agent_exit", "done"):
            folder = self.root / tool
            folder.mkdir()
            robot = Mock()
            robot.get_scene_state.return_value = {}
            pilot.save(folder / "next.json", dict(tool=tool))
            pilot.worker(robot, folder, "record")
            self.assertEqual(robot.done.call_count, int(tool == "done"))
            data = json.loads((folder / "trajectory.json").read_text())
            self.assertEqual(pilot.validate(data, live=True), [])
            with self.assertRaises(ValueError):
                pilot.validate(data)

    def test_missing_done(self):
        row = dict(status="failed", result=dict(agent=dict(error="missing_done"),
                   trusted_outcome=dict(termination_reason="missing_done", success=False)))
        self.assertTrue(pilot.missing_done(row))
        report = dict(environment="robowild",ledger_status="completed",
                      job_counts=dict(total=1, evaluated=1, successful=0, by_status=dict(failed=1)),
                      task_success_rates={"01-01": dict(jobs=1, evaluated=1, successful=0)})
        self.assertEqual(pilot.score(report, missing=True), 0)
        with self.assertRaises(ValueError):
            pilot.score(report)
        row["result"]["agent"]["error"] = "native_state_failure"
        self.assertFalse(pilot.missing_done(row))

    def test_scoring(self):
        generic = {
            "environment": "robowild",
            "ledger_status": "completed",
            "job_counts": dict(total=1, evaluated=1, successful=1, by_status=dict(completed=1)),
            "task_success_rates": {
                "27-05": dict(jobs=1, evaluated=1, successful=1)
            },
        }
        self.assertEqual(pilot.score(generic, "27-05"), 1)
        with self.assertRaises(ValueError):
            pilot.score(generic, "27-06")
        for success in (0, 1):
            report = dict(
                environment="robowild",
                ledger_status="completed",
                job_counts=dict(
                    total=1,
                    evaluated=1,
                    successful=success,
                    by_status=dict(completed=1),
                ),
                task_success_rates={
                    "01-01": dict(jobs=1, evaluated=1, successful=success)
                },
            )
            self.assertEqual(pilot.score(report), success)
            report["job_counts"]["evaluated"] = 0
            with self.assertRaises(ValueError):
                pilot.score(report)
