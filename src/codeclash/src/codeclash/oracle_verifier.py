"""Grade a submitted fixed-opponent reference using the pinned native tournament."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
from pathlib import Path
import shlex
import signal
from uuid import uuid4

from harbor.models.trial.config import TrialConfig
from harbor.models.verifier.result import VerifierResult
from harbor.verifier.verifier import Verifier

from .contract import config_digest, validate_task_config
from .handoff import HOST_RECEIPT
from .runtime.native_runner import cleanup_containers, execute, RUN_LABEL

BUNDLE = "reference-submission.json"
BUILTIN_ORACLE = "harbor.agents.oracle:OracleAgent"
PROBE = """
set -eu
cd /codeclash/evidence
if test -L /codeclash/evidence || test -L reference-submission.json; then exit 1; fi
if test ! -e reference-submission.json; then
    if test -f unsubmitted-task.json && test ! -L unsubmitted-task.json &&
       test "$(find . -mindepth 1 -maxdepth 1 -printf x)" = x; then
        echo unsubmitted
    else
        echo standard
    fi
    exit 0
fi
test -f reference-submission.json
test "$(find . -mindepth 1 -maxdepth 1 -printf x)" = x
test "$(wc -c < reference-submission.json)" -le 16777216
sha256sum reference-submission.json
"""


def is_builtin_oracle(config_path: Path) -> bool:
    # Harbor omits default values from the trusted host trial config, including
    # the entire agent field for its default built-in Oracle.
    agent = TrialConfig.model_validate_json(config_path.read_bytes()).agent
    if agent.import_path is None:
        return agent.name in ("oracle", BUILTIN_ORACLE)
    return agent.import_path == BUILTIN_ORACLE and agent.name in (None, "oracle")


def recover_run(run_id, manifest, report_path):
    def remaining():
        return execute(
            "docker",
            "ps",
            "-aq",
            "--no-trunc",
            "--filter",
            f"label={RUN_LABEL}={run_id}",
            timeout=15,
        ).splitlines()

    discovered = remaining()
    cleaned = []
    if discovered:
        tag = (
            f"codeclash-adapter/{manifest['arena']}:{manifest['upstream_commit'][:12]}"
        )
        image = json.loads(execute("docker", "image", "inspect", tag))[0]
        cleaned = cleanup_containers([], image["Id"], run_id)
    after = remaining()
    result = {
        "run_id": run_id,
        "discovered": discovered,
        "cleanup": cleaned,
        "remaining": after,
    }
    report_path.write_text(json.dumps(result, indent=2) + "\n")
    if after or any(not item.get("inventory_verified") for item in cleaned):
        raise RuntimeError("Could not verify interrupted competitive reference cleanup")


class CodeClashOracleVerifier(Verifier):
    def __init__(
        self, *, native_python=None, upstream_repo=None, timeout_sec=1200, **kwargs
    ):
        # All generated tasks use Harbor's separate verifier image with baked tests.
        super().__init__(skip_tests_upload=True, **kwargs)
        self.native_python = native_python or os.environ.get("CODECLASH_NATIVE_PYTHON")
        self.upstream_repo = upstream_repo or os.environ.get("CODECLASH_UPSTREAM_REPO")
        self.timeout_sec = timeout_sec

    def _handoff_config_path(self) -> Path:
        config_path = self.trial_paths.config_path
        config = TrialConfig.model_validate_json(config_path.read_bytes())
        if config.source_trial is not None and config.source_trial.path is not None:
            return config.source_trial.path / "config.json"
        return config_path

    async def _check_host_handoff(self) -> None:
        config_path = self._handoff_config_path()
        receipt_path = config_path.with_name(HOST_RECEIPT)
        if not receipt_path.is_file() or receipt_path.is_symlink():
            raise ValueError(
                "Completed CodeClash tournament has no trusted coordinator receipt"
            )
        receipt = json.loads(receipt_path.read_bytes())
        manifest = json.loads(
            (self.task.paths.task_dir / "tests/task-config.json").read_bytes()
        )
        if receipt["trial_config_sha256"] != hashlib.sha256(
            config_path.read_bytes()
        ).hexdigest() or receipt["task_config_sha256"] != config_digest(manifest):
            raise ValueError(
                "Coordinator receipt does not belong to this trial and task"
            )
        # Only the isolated verifier sees this command after collection has finished.
        # Use the host's fingerprint implementation even for previously built images.
        program = Path(__file__).with_name("handoff.py").read_text()
        checked = await self.environment.exec(
            command=f"python3 -c {shlex.quote(program)} /codeclash/evidence"
        )
        if checked.return_code != 0:
            raise ValueError("Could not fingerprint the collected CodeClash evidence")
        observed = json.loads(checked.stdout)
        if observed != {
            "run_id": receipt["run_id"],
            "evidence_sha256": receipt["evidence_sha256"],
        }:
            raise ValueError(
                "Collected evidence differs from the completed host tournament"
            )

    async def verify(self) -> VerifierResult:
        probe = await self.environment.exec(command=PROBE)
        if probe.return_code != 0:
            raise ValueError("Malformed reference handoff in the separate verifier")
        value = (probe.stdout or "").strip()
        if value == "unsubmitted":
            if self._handoff_config_path().with_name(HOST_RECEIPT).exists():
                raise ValueError(
                    "Completed coordinator handoff replaced by an empty submission"
                )
            result = await super().verify()
            if result.rewards != {"reward": 0}:
                raise ValueError("Untouched CodeClash submission must receive zero")
            return result
        if value == "standard":
            await self._check_host_handoff()
            return await super().verify()
        if not is_builtin_oracle(self.trial_paths.config_path):
            raise ValueError(
                "Only Harbor's built-in Oracle can use the packaged reference"
            )
        task_dir = self.task.paths.task_dir
        manifest_path = task_dir / "tests/task-config.json"
        manifest = validate_task_config(json.loads(manifest_path.read_bytes()))
        bundle = task_dir / "solution" / BUNDLE
        if (
            manifest["profile"] != "benchmark"
            or bundle.is_symlink()
            or not bundle.is_file()
        ):
            raise ValueError("Task has no packaged competitive reference solution")
        digest = hashlib.sha256(bundle.read_bytes()).hexdigest()
        if value != f"{digest}  {BUNDLE}":
            raise ValueError("Submitted reference differs from the packaged program")
        if not self.native_python or not self.upstream_repo:
            raise ValueError(
                "Set native_python and upstream_repo for the competitive verifier"
            )
        native_python = Path(self.native_python).expanduser().absolute()
        upstream = Path(self.upstream_repo).expanduser().resolve()
        out = self.trial_paths.verifier_dir
        out.mkdir(parents=True, exist_ok=True)
        # The submitted bytes have been authenticated above. Read the same bytes
        # from the trusted task package; never extract player-controlled paths on
        # the host. Only this offline reference evaluator uses packaged solutions.
        runner = Path(__file__).parent / "runtime/reference_runner.py"
        env = {
            k: os.environ[k]
            for k in (
                "PATH",
                "HOME",
                "USER",
                "LOGNAME",
                "LANG",
                "LC_ALL",
                "TMPDIR",
                "DOCKER_HOST",
                "DOCKER_CONTEXT",
            )
            if k in os.environ
        }
        env.update(
            PYTHON_DOTENV_DISABLED="1", MSWEA_SILENT_STARTUP="1", COPYFILE_DISABLE="1"
        )
        native_output = out / "reference-native"
        run_id = uuid4().hex
        with (out / "reference.log").open("wb") as stream:
            proc = await asyncio.create_subprocess_exec(
                str(native_python),
                str(runner),
                "--run-id",
                run_id,
                "--task-config",
                str(manifest_path),
                "--bundle",
                str(bundle),
                "--upstream-repo",
                str(upstream),
                "--output-dir",
                str(native_output),
                env=env,
                start_new_session=True,
                stdout=stream,
                stderr=asyncio.subprocess.STDOUT,
            )
            try:
                await asyncio.wait_for(proc.wait(), self.timeout_sec)
            finally:
                if proc.returncode is None:
                    # The native runner handles TERM and removes all run-labeled
                    # containers before exit. Let it complete that cleanup.
                    proc.terminate()
                    try:
                        await asyncio.wait_for(proc.wait(), 60)
                    except asyncio.TimeoutError:
                        os.killpg(proc.pid, signal.SIGKILL)
                        await proc.wait()
                if proc.returncode != 0:
                    # The outer verifier knows ownership before child creation.
                    # Recover if the child died while Docker was creating a container.
                    await asyncio.shield(
                        asyncio.to_thread(
                            recover_run,
                            run_id,
                            manifest,
                            out / "interrupted-cleanup.json",
                        )
                    )
        if proc.returncode:
            raise RuntimeError(
                f"Native reference execution failed ({proc.returncode}); inspect reference.log"
            )
        result = json.loads((native_output / "reference-result.json").read_text())
        if (
            result["status"] != "completed"
            or result["arena"] != manifest["arena"]
            or type(result["reward"]) is not int
            or result["reward"] not in (0, 1)
        ):
            raise ValueError("Invalid native competitive reference result")
        rewards = {"reward": result["reward"]}
        (out / "reward.json").write_text(json.dumps(rewards) + "\n")
        (out / "verification.json").write_text(
            json.dumps({**result, "source_bundle_sha256": digest}, indent=2) + "\n"
        )
        return VerifierResult(rewards=rewards)
