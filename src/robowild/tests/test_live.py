"""No network or simulator. Host integration tests use Harbor's own interpreter."""

import asyncio
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import shutil
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch

from robowild.adapter import RoboWildAdapter, TEMPLATE

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
if importlib.util.find_spec("harbor") is not None:
    import live_agent as live
    from manual import serve


class TestHandoff(unittest.TestCase):
    @unittest.skipUnless(
        importlib.util.find_spec("robowild_harness"), "Requires the upstream harness"
    )
    def test_native_prompts(self):
        from manual import export_prompts
        from robowild_harness.runtime.batch import (
            _attempt_prompt,
            _developer_instructions,
        )

        with tempfile.TemporaryDirectory() as tmp:
            destination = Path(tmp) / "prompts.json"
            with self.assertRaises(ValueError):
                export_prompts(destination, 0)
            export_prompts(destination, 2)
            prompts = json.loads(destination.read_text())
            images = (
                Path("/workspace/initial-0.png"),
                Path("/workspace/initial-1.png"),
            )
            for backend in ("codex", "claude"):
                self.assertEqual(
                    prompts[backend]["developer"], _developer_instructions(backend)
                )
                self.assertEqual(
                    prompts[backend]["attempt"],
                    _attempt_prompt(1, 1, images, failed=False, backend=backend),
                )

    def test_large_camera_packet(self):
        from manual import send_packet, receive_packet
        from queue import Queue

        channel = Queue()
        files = {"camera-0.png": b"x" * 1_200_000, "depth-0.npz": b"y" * 420_000}
        send_packet(channel, {"sequence": 2}, files)
        self.assertGreater(channel.qsize(), 3)
        self.assertEqual(receive_packet(channel, 1), ({"sequence": 2}, files))
        self.assertTrue(channel.empty())

    def test_modal_generation_and_default_restoration(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            contextlib.redirect_stdout(io.StringIO()),
        ):
            folder = Path(tmp)
            task = folder / "01-01-aloha"
            for modal in (True, False):
                RoboWildAdapter(
                    folder, task_ids=[task.name], overwrite=True, modal_verifier=modal
                ).run()
                config = tomllib.loads((task / "task.toml").read_text())
                self.assertEqual(config["agent"]["network_mode"], "no-network")
                self.assertEqual(config["environment"]["build_timeout_sec"], 3600)
                self.assertEqual(config["verifier"]["environment_mode"], "separate")
                self.assertEqual(
                    config["verifier"]["environment"].get("gpus", 0), int(not modal)
                )
                self.assertEqual(
                    (task / "tests/Dockerfile").read_bytes(),
                    (
                        TEMPLATE / ("environment" if modal else "tests") / "Dockerfile"
                    ).read_bytes(),
                )
                self.assertFalse((task / "solution/trajectory.json").exists())


@unittest.skipUnless("live_agent" in sys.modules, "Requires Harbor's interpreter")
class TestLive(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.task = self.root / "01-01-aloha"
        with contextlib.redirect_stdout(io.StringIO()):
            RoboWildAdapter(self.root, task_ids=[self.task.name]).run()
        self.spec = live.identity(self.task)

    def test_job_matches_native_recordings(self):
        from harbor.cli.config_sources import load_config_source
        from harbor.models.job.config import JobConfig
        from robowild.adapter import NATIVE

        job = JobConfig.model_validate(
            load_config_source(live.ROOT / "run_robowild.yaml")
        )
        self.assertEqual(job.n_concurrent_trials, 1)
        self.assertEqual([a.name for a in job.agents], ["oracle"])
        self.assertEqual(job.verifier.import_path, "live_agent:DockerReplay")
        self.assertCountEqual(job.datasets[0].task_names, NATIVE.keys())

    def test_inputs(self):
        for tool, args in [
            ("score", {}),
            ("step", {"actions": [[1] * 25]}),
            ("step", {"actions": [[True] * 17]}),
            ("done", {"reward": 1}),
            ("plan_motion", {"self": "other"}),
        ]:
            with self.assertRaises(ValueError):
                live.parse_request(json.dumps(dict(tool=tool, args=args)), self.spec)
        self.assertEqual(
            live.parse_request(
                json.dumps(dict(tool="step", args={"actions": [[0] * 17]})), self.spec
            )[1],
            "step",
        )
        (self.task / "tests/setup.json").write_text("{}")
        with self.assertRaises(ValueError):
            live.identity(self.task)

    async def test_live_loop(self):
        # Simulate the worker and the request/reply channel in a Harbor sandbox.
        scene = dict(
            sequence=1,
            images=[dict(path="/private/camera.png")],
            depth_frames=[dict(path="/private/depth.npz")],
            hold_action=[0] * 17,
        )
        calls = []
        sandbox = self.root / "workspace"
        sandbox.mkdir()

        class Environment:
            environment_dir = self.task / "environment"

            async def upload_file(self, src, target):
                if target.startswith("/logs/"):
                    self.artifact = json.loads(Path(src).read_text())
                else:
                    shutil.copyfile(src, sandbox / Path(target).name)

        env = Environment()

        async def worker(log, entry, *args):
            folder = Path(args[args.index("--out") + 1])
            folder.mkdir()
            (folder / "public.tar.gz").touch()
            (folder / "initial-scene.json").write_text(json.dumps(scene))
            for name in ("TASK.md", "API.md", "AGENTS.md"):
                (folder / name).write_text("original " + name)
            (folder / "prompts.json").write_text(
                json.dumps({"codex": dict(developer="native", attempt="Attempt 1/1.")})
            )
            (folder / "camera-0.png").write_bytes(b"before")
            (folder / "depth-0.npz").write_bytes(b"depth")
            for name, value in {
                "manifest.json": dict(
                    jobs=[
                        dict(
                            job_id="j",
                            assignment=dict(
                                task_id="01-01",
                                robot_type="Aloha",
                                control_mode="joint_position",
                                seed=0,
                                call_limit=live.INDEX["01-01"]["limit"],
                            ),
                        )
                    ]
                ),
                "batch.json": dict(
                    jobs={
                        "j": dict(
                            task_id="01-01",
                            status="completed",
                            result=dict(trusted_outcome=dict(success=True)),
                        )
                    }
                ),
                "report.json": dict(
                    environment="robowild",
                    ledger_status="completed",
                    job_counts=dict(
                        total=1, evaluated=1, successful=1, by_status=dict(completed=1)
                    ),
                    task_success_rates={
                        "01-01": dict(jobs=1, evaluated=1, successful=1)
                    },
                ),
            }.items():
                (folder / name).write_text(json.dumps(value))
            (folder / "reward.txt").write_text("1")
            shutil.copyfile(
                TEMPLATE / "tests/asset-revision", folder / "asset-revision"
            )

            def call(tool, **args):
                calls.append(tool)
                if tool == "step":
                    (folder / "camera-0.png").write_bytes(b"after")
                    (folder / "trajectory.json").write_text(
                        json.dumps(dict(spec=self.spec, batches=[args["actions"]]))
                    )
                    return {"scene_state": dict(scene, sequence=2)}
                return {"reward": 1}

            await asyncio.to_thread(serve, folder, call)

        requests = asyncio.Queue()
        replies = asyncio.Queue()

        async def command(env, cmd):
            if cmd == live.READ:
                return await requests.get()
            if cmd == live.REPLY:
                await replies.put(
                    json.loads((sandbox / ".robot-reply").read_text())["result"]
                )
            return ""

        class Agent:
            logs_dir = self.root / "agent"

            async def setup(self, environment):
                pass

            async def run(self, instruction, environment, context):
                assert instruction == "Attempt 1/1."
                assert (sandbox / "AGENTS.md").read_text() == "original AGENTS.md"
                assert not (sandbox / "prompts.json").exists()
                assert (sandbox / "robot.py").exists()
                start = json.loads((sandbox / "scene.json").read_text())
                assert (
                    start["images"][0]["path"]
                    == "/workspace/observation-000001-camera-0.png"
                )
                assert (
                    sandbox / "observation-000001-camera-0.png"
                ).read_bytes() == b"before"
                await requests.put(
                    json.dumps(
                        dict(tool="step", args=dict(actions=[start["hold_action"]]))
                    )
                )
                response = await replies.get()
                assert response["scene_state"]["sequence"] == 2
                assert (
                    sandbox / "observation-000002-camera-0.png"
                ).read_bytes() == b"after"
                assert (
                    sandbox / "observation-000001-camera-0.png"
                ).read_bytes() == b"before"
                latest = json.loads((sandbox / "latest_observation.json").read_text())
                assert latest == response["scene_state"]
                assert (sandbox / "initial-0.png").read_bytes() == b"before"
                await requests.put(json.dumps(dict(tool="done", args={})))
                assert await replies.get() == {}

        class Wrapped(live.LiveRobot, Agent):
            backend = "codex"

        with (
            patch.object(live, "modal_command", worker),
            patch.object(live, "checked", command),
        ):
            instance = Wrapped()
            await instance.setup(env)
            await asyncio.wait_for(instance.run("test", env, None), 8)
        self.assertEqual(calls, ["step", "done"])
        self.assertFalse((sandbox / "report.json").exists())
        self.assertFalse(hasattr(env, "artifact"))
        episode = self.root / "robowild-episode"
        self.assertEqual(
            json.loads((episode / "trajectory.json").read_text()),
            dict(spec=self.spec, batches=[[[0] * 17]]),
        )

        from types import SimpleNamespace

        (self.root / "config.json").write_text(
            json.dumps(
                dict(
                    trial_name=self.root.name,
                    agent=dict(import_path="live_agent:LiveHold"),
                )
            )
        )
        output = self.root / "verifier"
        verifier = live.ModalReplay(
            task=SimpleNamespace(task_dir=self.task),
            trial_paths=SimpleNamespace(trial_dir=self.root, verifier_dir=output),
            environment=env,
        )
        with patch.object(
            verifier, "replay", return_value=live.VerifierResult(rewards={"reward": 0})
        ):
            self.assertEqual((await verifier.verify()).rewards["reward"], 1)
            self.assertFalse(
                json.loads((output / "comparison.json").read_text())["agree"]
            )
        with patch.object(verifier, "replay", side_effect=RuntimeError):
            self.assertEqual((await verifier.verify()).rewards["reward"], 1)
            (episode / "reward.txt").write_text("0")
            with self.assertRaisesRegex(ValueError, "Inconsistent live"):
                await verifier.verify()

    async def test_setup_timeout_cancels_worker(self):
        from types import SimpleNamespace

        agent = live.LiveHold(logs_dir=self.root / "agent")
        agent.readiness_timeout = 0.02

        async def stalled(*args):
            await asyncio.Event().wait()

        with patch.object(live, "modal_command", stalled):
            with self.assertRaises(live.SimulatorSetupError):
                await agent.setup(
                    SimpleNamespace(environment_dir=self.task / "environment")
                )
        self.assertTrue(agent.worker.cancelled())
        self.assertFalse(agent.folder.parent.exists())

    async def test_docker_replay_requires_host_acceptance(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock

        env = SimpleNamespace(upload_file=AsyncMock())
        verifier = live.DockerReplay(
            task=SimpleNamespace(task_dir=self.task),
            trial_paths=SimpleNamespace(trial_dir=self.root),
            environment=env,
        )
        path = self.root / "candidate.json"
        with patch.dict(live.os.environ, OMNI_KIT_ACCEPT_EULA=""):
            with self.assertRaisesRegex(RuntimeError, "license"):
                await verifier.replay(self.root, path, self.spec)
            env.upload_file.assert_not_awaited()
        with (
            patch.dict(live.os.environ, OMNI_KIT_ACCEPT_EULA="YES"),
            patch.object(live.Verifier, "verify", new_callable=AsyncMock) as verify,
        ):
            await verifier.replay(self.root, path, self.spec)
            verify.assert_awaited_once()
            env.upload_file.assert_awaited_once_with(path, "/opt/rw/candidate.json")
            self.assertEqual(verifier.override_env["OMNI_KIT_ACCEPT_EULA"], "YES")

    async def test_failed_worker(self):
        async def crash():
            raise RuntimeError("Worker failed")

        with self.assertRaisesRegex(RuntimeError, "Worker failed"):
            await live.wait_file(self.root / "missing", asyncio.create_task(crash()))

    async def test_harbor_agent_factory(self):
        from harbor.agents.factory import AgentFactory
        from harbor.models.trial.config import AgentConfig

        for cls, model in (
            ("LiveClaudeCode", "anthropic/claude-sonnet-4-5"),
            ("LiveCodex", "openai/gpt-5"),
        ):
            agent = AgentFactory.create_agent_from_config(
                AgentConfig(import_path="live_agent:" + cls, model_name=model),
                logs_dir=self.root,
            )
            self.assertIsInstance(agent, live.LiveRobot)
            self.assertEqual(agent.model_name, model)
            agent.worker = object()
            with patch.object(agent, "_exec") as execute:
                await agent.exec_as_agent(None, "launch")
                options = execute.call_args.kwargs
                self.assertEqual(
                    options["cwd"],
                    "/workspace/scratch" if agent.backend == "claude" else "/workspace",
                )
                self.assertEqual(options["env"]["PYTHONPATH"], "/workspace")
                if agent.backend == "claude":
                    self.assertIn("CLAUDE_ENV_FILE", options["env"])
            agent.developer = "Robot's instructions.\nUse Python.\n"
            agent.images = ["/workspace/initial-0.png", "/workspace/initial-1.png"]
            import shlex

            args = shlex.split(agent.build_cli_flags())
            if agent.backend == "codex":
                self.assertEqual(
                    agent._build_effective_config()["developer_instructions"],
                    agent.developer,
                )
                self.assertEqual(
                    args[-4:], ["--image", agent.images[0], "--image", agent.images[1]]
                )
            else:
                settings = json.loads(args[args.index("--settings") + 1])
                self.assertEqual(
                    settings["hooks"]["PreToolUse"][0]["matcher"], "Read|Write|Edit"
                )
                self.assertEqual(args[-2], "--system-prompt")
                self.assertTrue(args[-1].startswith(agent.developer))
                self.assertIn("scratch/", args[-1])
                self.assertIn("/workspace", args[-1])

    async def test_replay_rejects_wrong_identity_before_gpu(self):
        from types import SimpleNamespace

        class FakeEnv:
            async def download_file(self, src, target):
                target.write_text(json.dumps({"spec": {}, "batches": [[[0] * 17]]}))

        config = self.root / "config.json"
        config.write_text(
            json.dumps(dict(trial_name=self.root.name, agent=dict(name="codex")))
        )
        verifier = live.ModalReplay(
            task=SimpleNamespace(task_dir=self.task),
            trial_paths=SimpleNamespace(
                trial_dir=self.root, verifier_dir=self.root / "verifier"
            ),
            environment=FakeEnv(),
        )
        with patch.object(live, "modal_command") as launch:
            with self.assertRaises(FileNotFoundError):
                await verifier.verify()
            config.write_text(json.dumps(dict(trial_name=self.root.name)))
            (self.task / "solution/trajectory.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "Unexpected oracle"):
                await verifier.verify()
            await FakeEnv().download_file("", self.task / "solution/trajectory.json")
            with self.assertRaisesRegex(ValueError, "identity"):
                await verifier.verify()
            launch.assert_not_called()
