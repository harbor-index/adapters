"""Harbor host relay. Only the Docker worker imports and runs the stage controller."""
from __future__ import annotations

import base64
import os
import shlex
import tempfile
import uuid
from pathlib import Path
from typing import Any

from .isolated import run_isolated
from .registry import SCENARIO_BY_TASK_ID, PROPOSED_PARITY_TASK_IDS


try:
    from harbor.agents.base import BaseAgent
    from harbor.environments.base import BaseEnvironment, HealthcheckError
    from harbor.models.agent.context import AgentContext
except ImportError:  # Allow importing module for offline inspection/unit tests
    HealthcheckError = RuntimeError
    BaseAgent = object  # type: ignore[misc,assignment]
    BaseEnvironment = Any  # type: ignore[misc,assignment]
    AgentContext = Any  # type: ignore[misc,assignment]

# Allow-listed environment variables forwarded from host into the inner agent
# when present (explicit BaseAgent extra_env always takes precedence).
FORWARDED_ENV_VARS: tuple[str, ...] = (
    "OPENAI_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "SII_AGENT_API_KEY",
    "SII_AGENT_API_BASE_URL",
    "SII_OPENAI_API_KEY",
    "SII_OPENAI_BASE_URL",
    "SII_TARGET_MODEL",
    "SII_AUTH_TYPE",
    "SII_MAX_TURNS",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
    "http_proxy",
    "https_proxy",
    "no_proxy",
)


def _require_docker(environment: BaseEnvironment) -> None:
    from harbor.environments.docker.docker import DockerEnvironment

    if not isinstance(environment, DockerEnvironment):
        raise RuntimeError("AgencyBench requires Harbor's isolated Docker environment")


class HarborContainerTransport:
    """Bridges the isolated ScenarioController to an inner agent inside a Harbor container."""

    def __init__(
        self,
        *,
        environment: BaseEnvironment,
        inner_agent: str,
        model_name: str | None,
        extra_env: dict[str, str] | None = None,
        fixture_cmd: str | None = None,
        persist_sii_session: bool = False,
    ) -> None:
        self._sii_history_path = f"/tmp/.agencybench_history_{uuid.uuid4().hex}.json" if persist_sii_session else None
        self._env = environment
        self._inner_agent = inner_agent
        self._model_name = model_name
        self._extra_env = dict(extra_env or {})
        if inner_agent == "sii" and model_name:
            self._extra_env["SII_TARGET_MODEL"] = model_name
            self._extra_env["SII_OPENAI_MODEL"] = model_name
            self._extra_env["PATH"] = "/opt/agency-sii/bin:/opt/inner/node_modules/.bin:/usr/local/bin:/usr/bin:/bin"
        self._fixture_cmd = fixture_cmd

    async def checked(self, command, **kwargs):
        response = await self._env.exec(command, **kwargs)
        if response.return_code != 0:
            raise HealthcheckError(f"{self._inner_agent} launch or workspace operation failed "
                               f"with status {response.return_code}")
        return response

    async def upload_archive(self, payload, target):
        if target not in ("/workspace", "/tmp/.agencybench_stages"):
            raise ValueError("Unexpected archive target")
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "transfer.tgz"
            archive.write_bytes(base64.b64decode(payload, validate=True))
            await self._env.upload_file(str(archive), "/tmp/agencybench-in.tgz")
        await self.checked(
            f"mkdir -p {target} && find {target} -mindepth 1 -delete && "
            f"tar -xzf /tmp/agencybench-in.tgz -C {target} && rm /tmp/agencybench-in.tgz",
            cwd="/",
        )

    async def exchange(self, *, subtask, attempt, prompt, workspace_notice, workspace):
        await self.upload_archive(workspace, "/workspace")
        with tempfile.TemporaryDirectory() as temp:
            message = Path(temp) / "prompt"
            message.write_text("\n\n".join(filter(None, (workspace_notice, prompt))), encoding="utf-8")
            await self._env.upload_file(str(message), "/tmp/.agencybench_prompt.txt")
            response = await self.checked(self._build_inner_command(), cwd="/workspace",
                                          env=self._extra_env or None)
            await self.checked("rm -f /tmp/.agencybench_prompt.txt && "
                               "tar -czf /tmp/agencybench-out.tgz -C /workspace .")
            archive = Path(temp) / "transfer.tgz"
            await self._env.download_file("/tmp/agencybench-out.tgz", str(archive))
            if archive.is_symlink() or not archive.is_file() or archive.stat().st_size > 80 * 1024**2:
                raise ValueError("Invalid stage archive")
            return {"output": response.stdout or "",
                    "workspace": base64.b64encode(archive.read_bytes()).decode("ascii")}

    def _build_inner_command(self) -> str:
        if self._inner_agent != "fixture" and not self._model_name:
            raise ValueError("Harbor -m is required for live inner agents")
        model = shlex.quote(self._model_name or "")
        if self._inner_agent == "fixture":
            return self._fixture_cmd or "true"
        if self._inner_agent == "claude-code":
            return f'claude -p "$(cat /tmp/.agencybench_prompt.txt)" --model {model} --dangerously-skip-permissions'
        if self._inner_agent == "codex":
            return f'codex exec --model {model} --full-auto "$(cat /tmp/.agencybench_prompt.txt)"'
        if self._inner_agent == "sii":
            if self._sii_history_path:
                code = Path(__file__).with_name("sii_history.py").read_text(encoding="utf-8")
                return shlex.join(["python3", "-c", code, self._sii_history_path])
            print_messages = (
                "  async for m in s.run(prompt, options=opts):\n"
                "    if getattr(m, 'type', None) == 'error': raise RuntimeError('SII turn failed')\n"
                "    print(m)\n"
            )
            return (
                "python3 -c "
                + shlex.quote(
                    "import asyncio, os; from pathlib import Path; "
                    "from sii_agent_sdk import SiiAgentOptions, SiiAgentSession; "
                    "prompt = Path('/tmp/.agencybench_prompt.txt').read_text(); "
                    "opts = SiiAgentOptions(cwd='/workspace', yolo=True, "
                    "model=os.environ['SII_TARGET_MODEL'], "
                    "auth_type=os.environ.get('SII_AUTH_TYPE', 'USE_OPENAI'), "
                    "max_turns=int(os.environ.get('SII_MAX_TURNS', '1000')), "
                    "env={'SII_ENABLE_DATA_UPLOAD': 'false'})\n"
                    "async def main():\n"
                    "  s = SiiAgentSession(opts)\n"
                    + print_messages + "asyncio.run(main())"
                )
            )
        raise ValueError(f"Unsupported inner_agent: {self._inner_agent!r}")


class AgencyBenchAgent(BaseAgent):
    """Harbor BaseAgent running AgencyBench's trusted multi-stage scenario loop."""

    def __init__(
        self,
        *args: Any,
        upstream_root: str | None = None,
        inner_agent: str = "sii",
        max_attempts: int | None = None,
        fixture_cmd: str | None = None,
        **kwargs: Any,
    ) -> None:
        super().__init__(*args, **kwargs)
        source = upstream_root or os.environ.get("AGENCYBENCH_UPSTREAM_ROOT")
        if not source:
            raise ValueError("Set AGENCYBENCH_UPSTREAM_ROOT or upstream_root")
        self._upstream_root = Path(source).resolve()
        self._inner_agent = inner_agent
        self._max_attempts = max_attempts
        self._fixture_cmd = fixture_cmd

    @staticmethod
    def name() -> str:
        return "agencybench-controller"

    def version(self) -> str | None:
        return "0.1.0"

    async def setup(self, environment: BaseEnvironment) -> None:
        _require_docker(environment)
        if self._inner_agent == "fixture":
            return
        if not self.model_name:
            raise ValueError("Harbor -m is required for live inner agents")
        commands = {
            "sii": ("command -v node && command -v sii-bridge && "
                    "python3 -c 'from sii_agent_sdk.session_state import ConversationTurn'"),
            "claude-code": "command -v claude && claude --version",
            "codex": "command -v codex && codex --version",
        }
        if self._inner_agent not in commands:
            raise ValueError("Unsupported inner agent")
        result = await environment.exec(commands[self._inner_agent])
        if result.return_code != 0:
            raise HealthcheckError(f"{self._inner_agent} setup failed ({result.return_code})")


    def _collect_forwarded_env(self) -> dict[str, str]:
        if self._inner_agent == "fixture":
            return {}
        provider = {"sii": "SII_", "codex": "OPENAI_", "claude-code": "ANTHROPIC_"}[self._inner_agent]
        env: dict[str, str] = {}
        for key in FORWARDED_ENV_VARS:
            if not key.startswith(provider) and not key.lower().endswith("_proxy"):
                continue
            val = os.environ.get(key)
            if val is not None:
                env[key] = val
        base_extra = getattr(self, "_extra_env", None)
        if isinstance(base_extra, dict):
            env.update(base_extra)
        return env

    async def run(
        self,
        instruction: str,
        environment: BaseEnvironment,
        context: AgentContext,
    ) -> None:
        _require_docker(environment)
        # Resolve scenario task_id from task metadata marker in instruction header.
        task_id = self._extract_task_id(instruction)
        spec = SCENARIO_BY_TASK_ID[task_id]
        upstream_dir = self._upstream_root / spec.upstream_rel_path
        if not upstream_dir.is_dir():
            raise FileNotFoundError(
                f"AgencyBench upstream scenario dir missing: {upstream_dir}. "
                "Set AGENCYBENCH_UPSTREAM_ROOT or --agent-kwarg upstream_root=..."
            )

        transport = HarborContainerTransport(
            environment=environment,
            inner_agent=self._inner_agent,
            model_name=self.model_name,
            extra_env=self._collect_forwarded_env(),
            fixture_cmd=self._fixture_cmd,
            persist_sii_session=self._inner_agent == "sii" and task_id in PROPOSED_PARITY_TASK_IDS,
        )
        attempts = int(self._max_attempts or spec.default_max_attempts)
        if attempts < 1:
            raise ValueError("max_attempts must be positive")
        try:
            await run_isolated(spec, upstream_dir, transport, attempts)
        except HealthcheckError:
            raise
        except Exception as exc:
            # Harbor 0.27 grades unknown exceptions. No successful snapshot
            # handoff means there is no valid trial to replay.
            raise HealthcheckError(f"Stage worker failed for {task_id}: {exc}") from exc

    @staticmethod
    def _extract_task_id(instruction: str) -> str:
        for line in instruction.splitlines()[:20]:
            stripped = line.strip()
            if stripped.startswith("<!-- agencybench_task_id:"):
                return stripped.split(":", 1)[1].replace("-->", "").strip()
        raise ValueError("Missing agencybench_task_id marker in instruction.md")
