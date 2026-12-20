"""Harbor host integrations. Never install the Modal client in the agent workspace."""

import asyncio
import json
import shlex
import shutil
from hashlib import sha256
from harbor.models.trial.config import AgentConfig
from harbor.verifier.verifier import Verifier
import os
from pathlib import Path
import runpy
import sys
from tempfile import TemporaryDirectory

from harbor.agents.installed.codex import Codex
from harbor.agents.installed.claude_code import ClaudeCode
from harbor.agents.nop import NopAgent
from harbor.models.verifier.result import VerifierResult
from harbor.verifier.base import BaseVerifier
from robowild.adapter import SETUPS, INDEX, TEMPLATE

ROOT = Path(__file__).resolve().parent
PILOT = runpy.run_path(str(TEMPLATE / "tests/pilot.py"))


def identity(task_dir):
    folder = Path(task_dir)
    task, robot, mode = SETUPS[folder.name]
    setup = json.loads((folder / "tests/setup.json").read_text())
    if setup != dict(task=task, robot=robot, limit=INDEX[task]["limit"]):
        raise ValueError("Inconsistent task identity")
    return dict(task=task, robot=robot, mode=mode, seed=0, version=1)


def check_license():
    if os.environ.get("OMNI_KIT_ACCEPT_EULA") != "YES":
        raise RuntimeError("Explicit NVIDIA license acceptance required on host")


async def modal_command(log, entry, *args):
    check_license()
    with log.open("wb") as stream:
        proc = await asyncio.create_subprocess_exec(
            sys.executable,
            "-m",
            "modal",
            "run",
            f"modal_pilot.py::{entry}",
            *args,
            cwd=ROOT,
            stdout=stream,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            if await proc.wait():
                if entry == "record":
                    raise RuntimeError(
                        "Live simulator exited. "
                        + log.read_text(errors="replace")[-500:]
                    )
                raise RuntimeError(f"Modal {entry} failed. See {log}")
        finally:
            if proc.returncode is None:
                proc.terminate()
                try:
                    await asyncio.wait_for(proc.wait(), 10)
                except TimeoutError:
                    proc.kill()
                    await proc.wait()


def audit_replay(run, path, spec):
    """Accept only the submitted commands and a consistent independent report."""
    reward = PILOT["score"](json.loads((run / "report.json").read_text()), spec["task"])
    audit = runpy.run_path(str(ROOT / "offline/coverage_report.py"))["audit"]
    key = spec["task"], spec["robot"]
    _, evidence = audit(
        run, {key: dict(mode=spec["mode"], limit=INDEX[spec["task"]]["limit"])}
    )
    if (run / "trajectory.json").read_bytes() != path.read_bytes() or (
        evidence["status"] == "verified"
    ) != bool(reward):
        raise ValueError("Inconsistent native score")
    return reward


def check_assets(folder):
    pin = (TEMPLATE / "tests/asset-revision").read_text().strip()
    if (folder / "asset-revision").read_text().strip() != pin:
        raise ValueError("Unexpected RoboWild asset revision")


def live_score(folder, spec):
    check_assets(folder)
    report = json.loads((folder / "report.json").read_text())
    [job] = json.loads((folder / "manifest.json").read_text())["jobs"]
    assignment = job["assignment"]
    expected = dict(
        task_id=spec["task"],
        robot_type=spec["robot"],
        control_mode=spec["mode"],
        seed=spec["seed"],
        call_limit=INDEX[spec["task"]]["limit"],
    )
    [(job_id, row)] = json.loads((folder / "batch.json").read_text())["jobs"].items()
    missing = PILOT["missing_done"](row)
    reward = PILOT["score"](report, spec["task"], missing=missing)
    outcome = row["result"]["trusted_outcome"]
    if (
        any(assignment.get(k) != v for k, v in expected.items())
        or job_id != job["job_id"]
        or row["task_id"] != spec["task"]
        or (row["status"] != "completed" and not missing)
        or outcome["success"] != reward
        or int((folder / "reward.txt").read_text()) != reward
    ):
        raise ValueError("Inconsistent live evaluation")
    return reward


def retain(trial, folder, spec):
    # The trial root is never mounted in either sandbox. Publish metadata last.
    episode = trial / "robowild-episode"
    episode.mkdir(mode=0o700)
    path = episode / "trajectory.json"
    for name in (
        path.name,
        "batch.json",
        "manifest.json",
        "report.json",
        "reward.txt",
        "asset-revision",
    ):
        shutil.copyfile(folder / name, episode / name)
    live_score(episode, spec)
    PILOT["save"](
        episode / "receipt.json",
        dict(trial=trial.name, spec=spec, sha256=sha256(path.read_bytes()).hexdigest()),
    )


class TrustedReplay:
    async def candidate(self, spec, root):
        trial = self.trial_paths.trial_dir
        config = json.loads((trial / "config.json").read_text())
        if config["trial_name"] != trial.name:
            raise ValueError("Wrong Harbor trial")
        # Harbor serializes configs with defaults omitted (including oracle).
        agent = AgentConfig.model_validate(config.get("agent", {}))
        if agent.name == "oracle" and not agent.import_path:
            path = root / "oracle.json"
            await self.environment.download_file(
                "/logs/artifacts/trajectory.json", path
            )
            expected = self.task.task_dir / "solution/trajectory.json"
            if path.read_bytes() != expected.read_bytes():
                raise ValueError("Unexpected oracle trajectory")
            return path, None
        episode = trial / "robowild-episode"
        receipt = json.loads((episode / "receipt.json").read_text())
        path = episode / "trajectory.json"
        if receipt != dict(
            trial=trial.name, spec=spec, sha256=sha256(path.read_bytes()).hexdigest()
        ):
            raise ValueError("Untrusted episode")
        return path, live_score(episode, spec)

    async def verify(self):
        spec = identity(self.task.task_dir)
        root = self.trial_paths.verifier_dir.resolve()
        root.mkdir(parents=True, exist_ok=True)
        source, reward = await self.candidate(spec, root)
        data = json.loads(source.read_text())
        path = root / "candidate.json"
        batches = PILOT["validate"](
            data, spec, INDEX[spec["task"]]["limit"], live=reward is not None
        )
        path.write_text(json.dumps(dict(spec=spec, batches=batches), allow_nan=False))
        if reward is None:
            return await self.replay(root, path, spec)

        comparison = dict(live=reward, replay=None, agree=None)
        if not batches:
            comparison["skipped"] = "no executed actions"
        else:
            try:
                result = await self.replay(root, path, spec)
                replay = result.rewards["reward"]
                comparison.update(replay=replay, agree=reward == replay)
            except Exception as exc:
                # A diagnostic failure cannot invalidate an evaluated live attempt.
                comparison["replay_error"] = type(exc).__name__
        PILOT["save"](root / "comparison.json", comparison)
        (root / "reward.txt").write_text(f"{reward}\n")
        return VerifierResult(rewards={"reward": reward})


class DockerReplay(TrustedReplay, Verifier):
    async def replay(self, root, path, spec):
        check_license()
        self.override_env["OMNI_KIT_ACCEPT_EULA"] = os.environ["OMNI_KIT_ACCEPT_EULA"]
        await self.environment.upload_file(path, "/opt/rw/candidate.json")
        self._skip_tests_upload = True
        return await Verifier.verify(self)


class ModalReplay(TrustedReplay, BaseVerifier):
    async def replay(self, root, path, spec):
        run = root / "native"
        await modal_command(
            root / "modal.log",
            "main",
            "--out",
            run,
            "--task",
            spec["task"],
            "--robot",
            spec["robot"],
            "--trajectory",
            path,
        )
        check_assets(run)
        reward = audit_replay(run, path, spec)
        (root / "reward.txt").write_text(f"{reward}\n")
        return VerifierResult(rewards={"reward": reward})


TOOLS = {
    "get_scene_state",
    "get_robot_state",
    "step",
    "solve_ik",
    "plan_motion",
    "get_camera_point_3d",
    "sensors_to_collision_world",
    "done",
}
READ = "python3 -I /workspace/robot.py read"
REPLY = "python3 -I /workspace/robot.py reply"
INSTALL = """set -eu
python3 -I /opt/robowild/install_workspace.py
chown -R agent:agent /workspace/sdk
"""
EDITABLE = """set -eu
cd /workspace
.venv/bin/python -I -m pip install --no-index --no-build-isolation --no-deps -e ./sdk
.venv/bin/python -c 'import robot_sdk, numpy, PIL; from robot import robot'
"""


async def wait_file(path, worker):
    while not path.is_file():
        if worker.done():
            await worker
            raise RuntimeError("Recorder exited before replying")
        await asyncio.sleep(0.1)


async def checked(env, command):
    res = await env.exec(
        command, user="root" if command == INSTALL else "agent", timeout_sec=180
    )
    if res.return_code:
        raise RuntimeError(f"Sandbox command failed: {res.stderr[:500]}")
    return res.stdout


async def publish(env, folder, value, filename):
    """Publish only the observation and associated public image files."""
    scene = value.get("scene_state", value) if isinstance(value, dict) else None
    if isinstance(scene, dict) and isinstance(scene.get("images"), list):
        sequence = int(scene["sequence"])
        for key, prefix, suffix in (
            ("images", "camera", ".png"),
            ("depth_frames", "depth", ".npz"),
        ):
            for i, frame in enumerate(scene.get(key, [])):
                name = f"{prefix}-{i}{suffix}"
                target = f"/workspace/observation-{sequence:06d}-{name}"
                await env.upload_file(folder / name, target)
                frame["path"] = target
        latest = folder / "latest_observation.json"
        latest.write_text(json.dumps(scene, allow_nan=False))
        await env.upload_file(latest, "/workspace/latest_observation.json")
    data = value if filename == "scene.json" else {"result": value}
    if isinstance(value, dict) and "rejection" in value:
        data = {"error": value["rejection"]}
    tmp = folder / "public.json"
    tmp.write_text(json.dumps(data, allow_nan=False))
    await env.upload_file(tmp, f"/workspace/{filename}")
    if filename == ".robot-reply":
        await checked(env, REPLY)


def parse_request(raw, spec):
    if len(raw) > 2000000:
        raise ValueError("Request too large")
    item = json.loads(raw)
    if (
        not isinstance(item, dict)
        or not isinstance(item.get("tool"), str)
        or item["tool"] not in TOOLS
    ):
        raise ValueError("Unsupported robot operation")
    args = item.get("args")
    if not isinstance(args, dict) or {"tool", "self"} & args.keys():
        raise ValueError("Invalid robot arguments")
    tool = item["tool"]
    if tool == "step":
        if set(args) != {"actions"}:
            raise ValueError("Pass only actions to step")
        PILOT["validate"]({"spec": spec, "batches": [args["actions"]]}, spec, 1)
    if tool == "done" and args:
        raise ValueError("done takes no arguments")
    return json.dumps(dict(tool=tool, args=args), allow_nan=False), tool


async def relay(env, folder, worker, spec, agent):
    while True:
        raw = await checked(env, READ)
        if agent.done() and not raw.strip():
            await agent
            PILOT["save"](folder / "request.json", dict(tool="agent_exit", args={}))
            return
        if not raw.strip():
            if worker.done():
                await worker
                raise RuntimeError("Robot session stopped")
            continue
        try:
            payload, tool = parse_request(raw, spec)
        except ValueError as exc:
            tmp = folder / "invalid.json"
            tmp.write_text(json.dumps({"error": str(exc)}))
            await env.upload_file(tmp, "/workspace/.robot-reply")
            await checked(env, REPLY)
            continue
        tmp = folder / "request.tmp"
        tmp.write_text(payload)
        tmp.replace(folder / "request.json")
        if tool == "done":
            await publish(env, folder, {}, ".robot-reply")
            return
        reply = folder / "reply.json"
        await wait_file(reply, worker)
        result = json.loads(reply.read_text())
        reply.unlink()
        await publish(env, folder, result, ".robot-reply")


class SimulatorSetupError(RuntimeError):
    """Simulator readiness failed before the model started."""


class LiveRobot:
    backend = None  # Scripted diagnostics do not send a model prompt.
    DEFAULT_SETUP_TIMEOUT_SEC = 1800
    readiness_timeout = 1200

    async def setup(self, environment):
        await super().setup(environment=environment)
        task_dir = Path(environment.environment_dir).parent
        self.spec = identity(task_dir)
        self.session_dir = TemporaryDirectory()
        tmp = self.session_dir.name
        folder = Path(tmp) / "session"
        worker = asyncio.create_task(
            modal_command(
                Path(tmp) / "live.log",
                "record",
                "--out",
                folder,
                "--setup-name",
                task_dir.name,
                "--bridge",
            )
        )
        self.folder = folder
        self.worker = worker
        try:
            async with asyncio.timeout(self.readiness_timeout):
                await wait_file(folder / "ready", worker)
            scene = json.loads((folder / "initial-scene.json").read_text())
            if self.backend:
                prompts = json.loads((folder / "prompts.json").read_text())[
                    self.backend
                ]
                self.developer = prompts["developer"]
                self.attempt = prompts["attempt"]
                self.images = [
                    f"/workspace/initial-{i}.png" for i in range(len(scene["images"]))
                ]
                if (
                    not self.images
                    or not self.developer.strip()
                    or not self.attempt.strip()
                ):
                    raise SimulatorSetupError(
                        "Missing RoboWild prompt or initial images"
                    )
                for i, destination in enumerate(self.images):
                    await environment.upload_file(
                        folder / f"camera-{i}.png", destination
                    )
            await environment.upload_file(
                folder / "public.tar.gz", "/opt/robowild/public.tar.gz"
            )
            await checked(environment, INSTALL)
            for name in ("API.md", "TASK.md", "AGENTS.md"):
                await environment.upload_file(folder / name, "/workspace/" + name)
            await environment.upload_file(
                ROOT / "robot_client.py", "/workspace/robot.py"
            )
            await checked(environment, EDITABLE)
            await publish(
                environment,
                folder,
                scene,
                "scene.json",
            )
        except TimeoutError as exc:
            await self.stop_session()
            raise SimulatorSetupError("RoboWild simulator readiness timed out") from exc
        except BaseException:
            await self.stop_session()
            raise

    async def exec_as_agent(
        self, environment, command, env=None, cwd=None, timeout_sec=None
    ):
        # Installation happens before the agent turn. Keep its own working directory.
        if getattr(self, "worker", None) is not None:
            env = {**(env or {}), "PYTHONPATH": "/workspace", "PYTHONNOUSERSITE": "1"}
            if self.backend == "claude":
                cwd = cwd or "/workspace/scratch"
                env["CLAUDE_ENV_FILE"] = "/opt/robowild/shell-start.sh"
            else:
                cwd = cwd or "/workspace"
        return await super().exec_as_agent(
            environment, command, env=env, cwd=cwd, timeout_sec=timeout_sec
        )

    async def stop_session(self, *tasks):
        for task in (*tasks, self.worker):
            task.cancel()
        await asyncio.gather(*tasks, self.worker, return_exceptions=True)
        self.session_dir.cleanup()

    async def run(self, instruction, environment, context):
        folder, worker, spec = self.folder, self.worker, self.spec
        tasks = []
        try:
            agent = asyncio.create_task(
                super().run(
                    self.attempt if self.backend else instruction, environment, context
                )
            )
            bridge = asyncio.create_task(
                relay(environment, folder, worker, spec, agent)
            )
            tasks.extend([agent, bridge])
            await asyncio.wait(
                [agent, bridge, worker], return_when=asyncio.FIRST_COMPLETED
            )
            if worker.done():
                await worker
            if agent.done():
                await agent
            await bridge
            await agent
            await worker
            path = folder / "trajectory.json"
            PILOT["validate"](
                json.loads(path.read_text()),
                spec,
                INDEX[spec["task"]]["limit"],
                live=True,
            )
            retain(self.logs_dir.parent, folder, spec)
        finally:
            await self.stop_session(*tasks)


class LiveCodex(LiveRobot, Codex):
    backend = "codex"

    def _build_effective_config(self, openai_base_url=None):
        config = super()._build_effective_config(openai_base_url)
        config["developer_instructions"] = self.developer
        return config

    def build_cli_flags(self):
        attachments = shlex.join(
            [arg for path in self.images for arg in ("--image", path)]
        )
        return f"{super().build_cli_flags()} {attachments}".strip()


class LiveClaudeCode(LiveRobot, ClaudeCode):
    backend = "claude"

    @staticmethod
    def file_hook():
        return {
            "matcher": "Read|Write|Edit",
            "hooks": [
                {
                    "type": "command",
                    "command": "python3 -I /opt/robowild/claude_hook.py",
                }
            ],
        }

    async def _upload_base_settings(self, environment):
        if self.config_source is not None:
            hooks = self._base_settings.setdefault("hooks", {}).setdefault(
                "PreToolUse", []
            )
            if self.file_hook() not in hooks:
                hooks.append(self.file_hook())
        await super()._upload_base_settings(environment)

    def build_cli_flags(self):
        # Pinned agents/claude.py uses the SDK's system_prompt, including this suffix.
        system = self.developer.rstrip() + (
            "\nEvery Bash command starts afresh in the workspace root, /workspace, which holds TASK.md and "
            "robot.py; relative Read, Write and Edit paths resolve there too. The reported working directory, "
            "scratch/, is only a writable area, so do not `cd ..` first.\n"
        )
        flags = super().build_cli_flags()
        if self.config_source is None:
            settings = {"hooks": {"PreToolUse": [self.file_hook()]}}
            flags += " --settings " + shlex.quote(json.dumps(settings))
        return f"{flags} --system-prompt {shlex.quote(system)}".strip()


class Hold(NopAgent):
    async def run(self, instruction, environment, context):
        output = await checked(
            environment,
            """cd /workspace && .venv/bin/python - <<'PY'
import json
from pathlib import Path
from robot import robot
def inspect(s):
    assert s["images"]
    for image in s["images"]:
        assert Path(image["path"]).read_bytes().startswith(b'\\x89PNG')
    print("Scene",s["sequence"],len(s["images"]),s.get("_harness",{}))
scene=json.loads(Path("scene.json").read_text())
inspect(scene)
result=robot.step(actions=[scene["hold_action"]])
assert result["executed_steps"]==1
inspect(result["scene_state"])
robot.done()
PY""",
        )
        (self.logs_dir / "hold.txt").write_text(output)


class LiveHold(LiveRobot, Hold):
    @staticmethod
    def name():
        return "robowild-live-hold"
