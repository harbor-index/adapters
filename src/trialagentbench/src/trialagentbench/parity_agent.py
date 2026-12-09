"""Parity agent: TrialAgentBench's own TrialEval loop, run inside a Harbor task container.

TrialAgentBench drives a model with its own tool-calling loop (Scenario 3), so this agent runs
that loop instead of porting it: ``parity/runner.py`` starts in the task container and calls
upstream's ``run_agent``. The model gets upstream's prompt (not ``instruction.md``), tools and
limits; code runs through upstream's own session class, answered by the container's ``docker``
stand-in. The original side of a parity experiment runs the same loop with the same flags.
One difference from upstream's session, which has no network and sees only its workspace: code
the model runs here is in the task container, so it can reach the hosts the task allows and
the run's log folder. It holds no key.

The endpoint comes from ``TRIALAGENTBENCH_PROVIDER_BASE_URL``, ``_API_KEY`` and ``_MODEL`` (the
model identifier sent on the wire), with no default. ``TRIALAGENTBENCH_PARITY_PARTICIPANT_DIR``
is the folder that ``uv run trialagentbench --split parity --output-dir
datasets/trialagentbench-parity --participant-dir parity-participant`` writes. Run the agent
with ``trialagentbench-parity.yaml``.
"""

import json
import os
import shlex
from pathlib import Path
from typing import Any, override

from harbor.agents.base import BaseAgent
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

PARITY_DIR = Path(__file__).resolve().parents[2] / "parity"
# In the task container, closed to the user that runs analysis code.
HOME = "/opt/trialagentbench-parity"
CATALOG = "trialeval-participant.assets.json"
# Its SHA-256 in the manifest of the pinned data release (full/release-set-manifest.json).
CATALOG_SHA256 = "dedbc0a36bb74e43b593635337f7bff234a6ade16e156cc3be194f0c2fe1590a"
ENDPOINT_VARIABLES = (
    "TRIALAGENTBENCH_PROVIDER_BASE_URL",
    "TRIALAGENTBENCH_PROVIDER_API_KEY",
    "TRIALAGENTBENCH_PROVIDER_MODEL",
)
PARTICIPANT_VARIABLE = "TRIALAGENTBENCH_PARITY_PARTICIPANT_DIR"
# Exit status of parity/runner.py for an outcome upstream reruns instead of scoring.
UNSCORED_EXIT_STATUS = 3


def read_environment(*names: str) -> list[str]:
    """Return the values of the named variables, failing if one is unset."""
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        raise RuntimeError(
            f"the parity agent has no default for {', '.join(missing)}: set it"
        )
    return [os.environ[name] for name in names]


class TrialAgentBenchParityAgent(BaseAgent):
    """Run upstream's TrialEval loop in the task container against an OpenAI-compatible endpoint."""

    def __init__(self, *args: Any, repetition: int = 1, **kwargs: Any) -> None:
        """``repetition`` is the run number, recorded as upstream's request replicate."""
        super().__init__(*args, **kwargs)
        self._repetition = int(repetition)

    @staticmethod
    @override
    def name() -> str:
        return "trialagentbench-parity-agent"

    @override
    def version(self) -> str:
        return "1.0.0"

    async def _exec(self, environment: BaseEnvironment, command: str) -> None:
        result = await environment.exec(command, cwd="/", timeout_sec=600)
        if result.return_code != 0:
            raise RuntimeError(
                f"`{command[:200]}` failed in the task container ({result.return_code}): "
                f"{(result.stdout or '')[-2000:]}{(result.stderr or '')[-2000:]}"
            )

    @override
    async def setup(self, environment: BaseEnvironment) -> None:
        read_environment(*ENDPOINT_VARIABLES)  # fail before any work in the container
        participant = Path(read_environment(PARTICIPANT_VARIABLE)[0])
        self._task_id = json.loads(
            (environment.environment_dir / "task.json").read_text()
        )["task_id"]

        await self._exec(
            environment,
            f"rm -rf {HOME} && mkdir -p {HOME}/participant/root && chmod 700 {HOME}",
        )
        await environment.upload_file(PARITY_DIR / "runner.py", f"{HOME}/runner.py")
        await environment.upload_file(
            participant / CATALOG, f"{HOME}/participant/{CATALOG}"
        )
        await environment.upload_dir(
            participant / "tasks" / self._task_id, f"{HOME}/participant/root"
        )
        # The provider's client: the packages upstream's uv.lock holds for it that the task image
        # lacks, at the lock's versions and nothing else. The runner puts this folder last on its
        # import path, behind upstream's packages and the image's libraries.
        await self._exec(
            environment,
            "python -m pip install --quiet --no-cache-dir --only-binary :all: --no-deps "
            "--disable-pip-version-check --root-user-action=ignore "
            f"--target {HOME}/lib openai==3.6.0 httpx2==2.12.0 httpcore2==2.12.0 "
            "anyio==4.14.2 h11==0.16.0 idna==3.19 jiter==0.16.0 sniffio==1.3.1 "
            "truststore==0.10.4",
        )

    @override
    async def run(
        self, instruction: str, environment: BaseEnvironment, context: AgentContext
    ) -> None:
        # ``instruction`` is the shell translation of upstream's prompt for ordinary agents; the
        # loop builds its own, untranslated, from the participant files.
        base_url, api_key, model = read_environment(*ENDPOINT_VARIABLES)
        # The flags of `trialagentbench run trialeval` that upstream's campaign passes for the
        # headline panel (tools/campaign.py::_native_arguments): the panel's values
        # (main/headline-panel.json) and CampaignModelV1's defaults. Only the model and the run
        # number vary. The transport is `openai`, any OpenAI-compatible endpoint; the campaign
        # itself pins an OpenRouter route.
        # fmt: off
        flags = [
            "--participant-release", f"{HOME}/participant/{CATALOG}",
            "--expected-sha256", CATALOG_SHA256,
            "--model", model, "--provider", "openai",
            "--condition-id", "primary", "--analysis-language", "python_r",
            "--request-replicate-id", f"request-{self._repetition}",
            "--max-tokens", "32768", "--request-timeout-seconds", "90",
            "--provider-max-attempts", "5", "--provider-retry-base-delay-seconds", "2.0",
            "--provider-unavailability-policy", "charge_all_v1",
            "--turns", "50", "--workers", "1", "--item-watchdog-seconds", "3600",
            "--procedure-assistance", "output_contract_only", "--quiet",
            "--task-id", self._task_id, "--omit-temperature",
        ]
        # fmt: on
        command = shlex.join(
            [
                "python",
                "-I",  # never import from /workspace, which analysis code writes to
                f"{HOME}/runner.py",
                "--participant-root",
                f"{HOME}/participant/root",
                "--output-dir",
                f"{self.environment_logs_dir}/parity",
                *flags,
            ]
        )
        # Upstream's provider reads the endpoint from the OpenAI SDK's variables; the key goes
        # to this one process and into no file.
        result = await environment.exec(
            command,
            cwd="/",
            env={"OPENAI_BASE_URL": base_url, "OPENAI_API_KEY": api_key},
        )
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        output = f"{result.stdout or ''}\n{result.stderr or ''}"
        (self.logs_dir / "runner-output.txt").write_text(
            f"exit code {result.return_code}\n{output}"
        )
        if result.return_code == UNSCORED_EXIT_STATUS:
            # An evaluator error, a cancellation or an unavailable provider: upstream reruns the
            # task, it does not score it. Harbor records an error for the trial.
            raise RuntimeError(
                f"an infrastructure outcome, not a score; rerun the task: {output[-500:]}"
            )
        if result.return_code != 0:
            raise RuntimeError(
                f"the parity runner failed ({result.return_code}): {output[-3000:]}"
            )

        summary = json.loads((result.stdout or "").splitlines()[-1])
        context.n_input_tokens = summary["usage"]["prompt_tokens"]
        context.n_cache_tokens = summary["usage"]["cached_tokens"]
        context.n_output_tokens = summary["usage"]["completion_tokens"]
        context.metadata = {
            key: summary[key]
            for key in (
                "status",
                "failure_type",
                "turns_used",
                "response_written",
                "condition_provenance",
            )
        }
