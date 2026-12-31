"""Harbor host relay. Only the Docker worker imports and runs the stage controller."""
from __future__ import annotations

import base64
import json
import os
import re
import shlex
import subprocess
import tempfile
import uuid
from pathlib import Path
from typing import Any

from .isolated import AgentOutputError, InvalidWorkspace, run_isolated
from .registry import SCENARIO_BY_TASK_ID


try:
    from harbor.agents.base import BaseAgent
    from harbor.agents.installed.base import (ApiError, ContextWindowExceededError, NonZeroAgentExitCodeError)
    from harbor.environments.base import BaseEnvironment, HealthcheckError
    from harbor.models.agent.context import AgentContext
except ImportError:  # Allow importing module for offline inspection/unit tests
    class HealthcheckError(RuntimeError):
        pass

    class NonZeroAgentExitCodeError(RuntimeError):
        pass

    class ApiError(NonZeroAgentExitCodeError):
        pass

    class ContextWindowExceededError(NonZeroAgentExitCodeError):
        pass

    BaseAgent = object  # type: ignore[misc,assignment]
    BaseEnvironment = Any  # type: ignore[misc,assignment]
    AgentContext = Any  # type: ignore[misc,assignment]

# Allow-listed environment variables forwarded from host into the inner agent
# when present (explicit BaseAgent extra_env always takes precedence).
FORWARDED_ENV_VARS: tuple[str, ...] = (
    "OPENAI_API_KEY",
    "CODEX_API_KEY",
    "OPENAI_BASE_URL",
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_BASE_URL",
    "SII_AGENT_API_KEY",
    "SII_AGENT_API_BASE_URL",
    "SII_OPENAI_API_KEY",
    "SII_OPENAI_BASE_URL",
    "SII_TARGET_MODEL",
    "SII_AUTH_TYPE",
    "SII_USERNAME",
    "SII_PASSWORD",
    "SII_SYSTEM_PROMPT",
    "BRIDGE_TIMEOUT_MS",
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
        raise HealthcheckError("AgencyBench requires Harbor's isolated Docker environment")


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
        runner_family: str = "",
        logs_dir: Path | None = None,
    ) -> None:
        self._sii_history_path = f"/tmp/.agencybench_history_{uuid.uuid4().hex}.json" if inner_agent == "sii" else None
        self._env = environment
        self._inner_agent = inner_agent
        self._model_name = model_name
        self._extra_env = dict(extra_env or {})
        if inner_agent == "sii" and model_name:
            tools = runner_family in {"code_loss_single", "mcp_filesystem"}
            self._extra_env.setdefault("SII_AUTH_TYPE", "USE_OPENAI_WITH_SII_TOOLS" if tools else "USE_OPENAI")
            self._extra_env["SII_TARGET_MODEL"] = model_name
            self._extra_env["SII_OPENAI_MODEL"] = model_name
            self._extra_env["PATH"] = "/opt/agency-sii/bin:/opt/inner/node_modules/.bin:/usr/local/bin:/usr/bin:/bin"
        if inner_agent in ("codex", "claude-code"):
            self._extra_env["HOME"] = "/home/agencyrunner"
        if inner_agent == "codex" and "CODEX_API_KEY" not in self._extra_env and self._extra_env.get("OPENAI_API_KEY"):
            self._extra_env["CODEX_API_KEY"] = self._extra_env["OPENAI_API_KEY"]
        self._fixture_cmd = fixture_cmd
        self._continues = runner_family in {"backend_cpp_rubric", "backend_java_rubric",
            "backend_py_rubric", "code_mse_rubric", "research_rubric"}
        self._logs_dir = logs_dir

    def _record(self, stage, attempt, code, outcome, assistant_text=""):
        if self._logs_dir is not None:
            self._logs_dir.mkdir(parents=True, exist_ok=True)
            # Never store raw bridge stderr. Redact before truncating.
            text = assistant_text or ""
            for key, value in self._extra_env.items():
                if value and (key.endswith(("_KEY", "_PASSWORD", "_USERNAME", "_URL")) or key.lower().endswith("_proxy")):
                    text = text.replace(value, "[redacted]")
            text = re.sub(r"(?i)(bearer\s+)\S+", r"\1[redacted]", text)
            with (self._logs_dir / "agencybench-turns.jsonl").open("a", encoding="utf-8") as log:
                log.write(json.dumps(dict(stage=stage, attempt=attempt, agent=self._inner_agent,
                                          exit_code=code, outcome=outcome, assistant_text=text[:16384])) + "\n")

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

    async def validate_provider(self):
        # Check the installed SDK's auth contract before handing out the first prompt.
        if self._inner_agent == "sii":
            code = Path(__file__).with_name("sii_history.py").read_text(encoding="utf-8")
            await self.checked(shlex.join(["python3", "-I", "-c", code, "--check"]),
                               env=self._extra_env, cwd="/")
        elif self._inner_agent == "codex":
            # Some runtimes launch Codex but reject every workspace tool inside
            # its nested Linux sandbox; the CLI may nevertheless return zero.
            result = await self._env.exec(
                "codex sandbox linux --full-auto -- /bin/true", cwd="/tmp",
                env={"HOME": "/home/agencyrunner"}, user="agencyrunner",
            )
            if result.return_code != 0:
                raise HealthcheckError(
                    "Codex workspace-write sandbox preflight failed. Use a Linux "
                    "runner supporting the pinned CLI's Landlock/seccomp sandbox; "
                    "do not count this trial as a model result."
                )

        elif self._inner_agent == "claude-code":
            # 2.0.76 lacks failIfUnavailable. Fail closed unless bubblewrap can
            # start here with normal Docker isolation and the unprivileged user.
            await self.checked(
                "bwrap --unshare-all --die-with-parent --ro-bind / / "
                "--dev /dev --proc /proc --tmpfs /tmp /bin/true",
                cwd="/tmp", user="agencyrunner", env={"HOME": "/home/agencyrunner"},
            )

    async def exchange(self, *, subtask, attempt, prompt, workspace_notice, workspace):
        await self.upload_archive(workspace, "/workspace")
        with tempfile.TemporaryDirectory() as temp:
            message = Path(temp) / "prompt"
            message.write_text("\n\n".join(filter(None, (workspace_notice, prompt))), encoding="utf-8")
            await self._env.upload_file(str(message), "/tmp/.agencybench_prompt.txt")
            exec_user = {}
            if self._inner_agent in ("codex", "claude-code"):
                await self.checked("chown -R -h agencyrunner:agencyrunner /workspace && chmod 0644 /tmp/.agencybench_prompt.txt", cwd="/")
                exec_user = {"user": "agencyrunner"}
                if self._inner_agent == "codex":
                    await self.checked("git init -q", cwd="/workspace", **exec_user)
            try:
                response = await self._env.exec(self._build_inner_command(), cwd="/workspace", **exec_user,
                                                env=self._extra_env or None)
            except TimeoutError as exc:
                raise AgentOutputError(f"{self._inner_agent} timed out on {subtask}") from exc
            code = response.return_code
            outcome = "empty_reply" if code else "completed"
            if self._inner_agent == "sii" and code in (75, 76, 77):
                outcome = {75: "provider_failure", 76: "context_limit", 77: "bridge_timeout"}[code]
                if code in (75, 77):
                    self._record(subtask, attempt, code, outcome)
                    raise ApiError(f"SII {outcome} on {subtask}")
                # A model context failure has no new reply, but any files
                # are real. The controller applies the native per-scenario
                # retry/stop rules, including Code/6–7 and MCP/2.
            if code and code != 76 and self._inner_agent == "sii":
                self._record(subtask, attempt, code, "sii_runner_failure")
                raise HealthcheckError(f"SII runner failed with exit status {code}")
            if code in (126, 127):
                self._record(subtask, attempt, code, "launch_failure")
                raise HealthcheckError(f"{self._inner_agent} command could not start ({code})")
            if code and self._inner_agent in ("codex", "claude-code"):
                self._record(subtask, attempt, code, "standard_agent_failure")
                # Without a classified protocol receipt no model reward can be
                # attributed to a CLI exit failure (API/auth/launch/stderr).
                raise ApiError(f"{self._inner_agent} failed with exit status {code}")
            if code and not self._continues and not (self._inner_agent == "sii" and code == 76):
                self._record(subtask, attempt, code, "agent_exit")
                raise AgentOutputError(f"{self._inner_agent} exited with status {code}")
            self._record(subtask, attempt, code, outcome,
                         "" if code else getattr(response, "stdout", "") or "")
            packed = await self._env.exec(
                "rm -f /tmp/.agencybench_prompt.txt && "
                "tar --exclude=./.git --exclude=./.venv --exclude=__pycache__ -czf /tmp/agencybench-out.tgz -C /workspace . "
                "&& test $(stat -c %s /tmp/agencybench-out.tgz) -le 83886080"
            )
            if packed.return_code != 0:
                raise InvalidWorkspace("Unable to package the submission within the workspace limit")
            archive = Path(temp) / "transfer.tgz"
            await self._env.download_file("/tmp/agencybench-out.tgz", str(archive))
            if archive.is_symlink() or not archive.is_file() or archive.stat().st_size > 80 * 1024**2:
                raise InvalidWorkspace("Invalid stage archive")
            return {"output": "" if code else response.stdout or "",
                    "workspace": base64.b64encode(archive.read_bytes()).decode("ascii")}

    def _build_inner_command(self) -> str:
        if self._inner_agent != "fixture" and not self._model_name:
            raise ValueError("Harbor -m is required for live inner agents")
        model = shlex.quote(self._model_name or "")
        if self._inner_agent == "fixture":
            return self._fixture_cmd or "true"
        if self._inner_agent == "claude-code":
            return f'claude -p "$(cat /tmp/.agencybench_prompt.txt)" --model {model} --permission-mode acceptEdits --setting-sources user'
        if self._inner_agent == "codex":
            return f'codex exec --model {model} --full-auto "$(cat /tmp/.agencybench_prompt.txt)"'
        if self._inner_agent == "sii":
            code = Path(__file__).with_name("sii_history.py").read_text(encoding="utf-8")
            return shlex.join(["python3", "-I", "-c", code, self._sii_history_path])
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
            raise HealthcheckError("Harbor -m is required for live inner agents")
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
        providers = {"sii": ("SII_", "OPENAI_", "BRIDGE_TIMEOUT_MS"),
                     "codex": ("OPENAI_", "CODEX_API_KEY"), "claude-code": ("ANTHROPIC_",)}
        explicit = getattr(self, "_extra_env", {}) or {}
        env = {}
        for key in FORWARDED_ENV_VARS:
            if key.startswith(providers[self._inner_agent]) or key.lower().endswith("_proxy"):
                value = explicit.get(key, os.environ.get(key))
                if value is not None:
                    env[key] = value
        if self._inner_agent == "sii":
            # Resolve a provider as a pair. Never send an ambient key to an
            # unrelated endpoint just because an alias for that endpoint exists.
            pairs = (
                ("SII_AGENT_API_KEY", "SII_AGENT_API_BASE_URL", "https://openrouter.ai/api/v1"),
                ("SII_OPENAI_API_KEY", "SII_OPENAI_BASE_URL", "https://api.openai.com/v1"),
                ("OPENAI_API_KEY", "OPENAI_BASE_URL", "https://api.openai.com/v1"),
            )
            for source in (explicit, env):
                selected = next((pair for pair in pairs if source.get(pair[0])), None)
                if selected:
                    key, url, default = selected
                    other_urls = [env.get(alias) for _, alias, _ in pairs if alias != url]
                    if not env.get(url) and any(other_urls):
                        raise HealthcheckError(f"Set {url} for the selected provider")
                    secret, endpoint = source[key], env.get(url) or default
                    for key_name, url_name, _ in pairs:
                        env[key_name], env[url_name] = secret, endpoint
                    break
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
            raise HealthcheckError(
                f"AgencyBench upstream scenario dir missing: {upstream_dir}. "
                "Set AGENCYBENCH_UPSTREAM_ROOT or --agent-kwarg upstream_root=..."
            )

        transport = HarborContainerTransport(
            environment=environment,
            inner_agent=self._inner_agent,
            model_name=self.model_name,
            extra_env=self._collect_forwarded_env(),
            fixture_cmd=self._fixture_cmd,
            runner_family=spec.runner_family,
            logs_dir=getattr(self, "logs_dir", None),
        )
        attempts = int(self._max_attempts or spec.default_max_attempts)
        if attempts < 1:
            raise ValueError("max_attempts must be positive")
        try:
            await transport.validate_provider()
            await run_isolated(spec, upstream_dir, transport, attempts)
        except AgentOutputError as exc:
            raise NonZeroAgentExitCodeError(str(exc)) from exc
        except (HealthcheckError, NonZeroAgentExitCodeError):
            raise
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
            # Worker startup, transport or grader infrastructure errors.
            raise HealthcheckError(f"Stage worker failed for {task_id}: {exc}") from exc

    @staticmethod
    def _extract_task_id(instruction: str) -> str:
        for line in instruction.splitlines()[:20]:
            stripped = line.strip()
            if stripped.startswith("<!-- agencybench_task_id:"):
                return stripped.split(":", 1)[1].replace("-->", "").strip()
        raise ValueError("Missing agencybench_task_id marker in instruction.md")
