"""agentif-direct: a single-call Harbor agent that reproduces AgentIF's prediction stage.

AgentIF scores a model's single reply to the original conversation. This agent makes exactly
the request upstream makes, by calling the unmodified upstream ``process_single_entry``
(code4eval/0.prediction_api.py at the pinned commit) with the arguments upstream
``batch_eval.py`` builds from a model config (``configs/<model>.yaml``) and mode:

- messages: the task's ``/opt/agentif/messages.json`` (= upstream ``input``), unchanged
- sampling, thinking switch, extra_body, system-prompt prefix, max_model_len trimming,
  retries and ``</think>`` handling: all upstream code
- ``--no_cache``, as batch_eval always passes

The reply is written to ``/workspace/response.txt`` for the verifier. Like upstream, a reply
that fails after all retries is scored as the empty reply (upstream drops it, then
``add_missing_from_reference`` scores it as ""), and that failure is recorded in
``prediction.json`` so agentif-aggregate can apply upstream's consecutive-failure abort per job.

Errors matching upstream's ``FATAL_API_ERROR`` (auth, billing, quota) abort upstream's whole
run. Here they raise one of Harbor's own error types, whose policy gives the trial no valid
reward, so it can never be graded as an empty reply:

- auth (401/403, unauthorized, invalid key or token): ``AgentAuthenticationError``
  (not retried, not graded, no valid reward)
- billing / quota (402, insufficient, balance, quota, billing, arrears):
  ``ApiUsageLimitError`` (no valid reward; the reference configs also turn off grading and
  retries for it so no judge call is spent on it)

Run it with an upstream-format API model config, e.g. (from the repository root):

    harbor run -c src/agentif/run_agentif_direct.yaml

The agent runs on the Harbor host; the task container needs no network for it.
"""

from __future__ import annotations

import argparse
import asyncio
import importlib.util
import json
import os
import re
import sys
from pathlib import Path
from typing import Any

import yaml
from harbor.agents.base import BaseAgent
from harbor.agents.installed.base import AgentAuthenticationError, ApiUsageLimitError
from harbor.environments.base import BaseEnvironment
from harbor.models.agent.context import AgentContext

UPSTREAM_CODE_DIR = Path(__file__).resolve().parent / "upstream" / "code4eval"
MESSAGES_PATH = "/opt/agentif/messages.json"
RESPONSE_PATH = "/workspace/response.txt"
AGENT_VERSION = "1.1.0"

# The auth part of upstream's FATAL_API_ERROR; the rest of it (402, insufficient, balance, quota,
# billing, arrears) is a usage limit.
AUTH_ERROR = re.compile(r"401|403|unauthorized|invalid.{0,20}(api.?key|token)", re.IGNORECASE)


def fatal_error_type(prediction, error: str) -> type[Exception] | None:
    """The Harbor error to raise for a failed prediction, or None when upstream scores it as ""."""
    if not prediction.FATAL_API_ERROR.search(error):
        return None
    return AgentAuthenticationError if AUTH_ERROR.search(error) else ApiUsageLimitError


def load_prediction_module():
    """Import upstream 0.prediction_api.py (its file name is not importable by name)."""
    if str(UPSTREAM_CODE_DIR) not in sys.path:
        sys.path.insert(0, str(UPSTREAM_CODE_DIR))  # upstream does `from model import APIModel`
    spec = importlib.util.spec_from_file_location(
        "agentif_upstream_prediction_api", UPSTREAM_CODE_DIR / "0.prediction_api.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def expand_env(obj):
    """Same as upstream batch_eval.expand_env: expand ${VAR} / $VAR in every YAML string."""
    if isinstance(obj, str):
        return os.path.expandvars(obj)
    if isinstance(obj, list):
        return [expand_env(x) for x in obj]
    if isinstance(obj, dict):
        return {k: expand_env(v) for k, v in obj.items()}
    return obj


def resolve_env_value(d: dict, key: str, default: str = "") -> str:
    """Same lookup as upstream batch_eval.resolve_env_value: `<key>_env` wins, then `<key>`."""
    env = d.get(f"{key}_env")
    if env and os.environ.get(env):
        return os.environ[env]
    return d.get(key) or default


def prediction_args(
    config_path: Path, mode: str, cache_path: Path, upstream_root: Path | None = None
) -> argparse.Namespace:
    """The argparse namespace 0.prediction_api.py would get from batch_eval for this config.

    Mirrors batch_eval.load_models (backend=api), APIBackend and prediction_cmd, plus the
    defaults of 0.prediction_api.py's argument parser for everything batch_eval does not pass.
    """
    c = expand_env(yaml.safe_load(config_path.read_text(encoding="utf-8")) or {})
    c.setdefault("model_name", config_path.stem)
    if c.get("backend", "vllm") != "api":
        raise ValueError(f"{config_path}: agentif-direct needs backend: api (got {c.get('backend')!r})")
    api = dict(c.get("api") or {})
    base_url = resolve_env_value(api, "base_url")
    if not base_url:
        raise ValueError(f"{config_path}: api.base_url (or its base_url_env) is empty")
    api_key = resolve_env_value(api, "api_key", default="EMPTY")
    served_model_name = c.get("served_model_name") or api.get("model") or c["model_name"]
    modes = c["modes"]
    if mode not in modes:
        raise ValueError(f"{config_path}: mode {mode!r} not in {sorted(modes)}")
    mcfg = modes[mode]

    enable_thinking = "none"
    if "enable_thinking" in mcfg and mcfg["enable_thinking"] is not None:
        enable_thinking = "true" if mcfg["enable_thinking"] else "false"
    prefix = mcfg.get("system_prompt_prefix_json", c.get("system_prompt_prefix_json"))
    if prefix:
        root = upstream_root or config_path.resolve().parent.parent
        prefix = str(Path(prefix) if Path(prefix).is_absolute() else root / prefix)

    return argparse.Namespace(
        llm_backbone=served_model_name,
        llm_url=base_url.rstrip("/"),
        api_key=api_key,
        cache=str(cache_path),
        no_cache=True,
        max_tokens=int(mcfg["max_tokens"]),
        temperature=float(mcfg["temperature"]),
        max_model_len=api.get("max_model_len"),
        enable_thinking=enable_thinking,
        top_p=mcfg.get("top_p"),
        top_k=mcfg.get("top_k"),
        min_p=mcfg.get("min_p"),
        presence_penalty=mcfg.get("presence_penalty"),
        repetition_penalty=mcfg.get("repetition_penalty"),
        extra_body=json.dumps(mcfg["extra_body"], ensure_ascii=False) if mcfg.get("extra_body") else None,
        raw_harmony=c.get("request_mode") == "raw_harmony",
        system_prompt_prefix_json=prefix,
        # 0.prediction_api.py parser defaults that batch_eval does not override
        input_dir="data/",
        output_dir="results/prediction/model",
        num_workers=1,
        max_consecutive_failures=8,
    )


class AgentIFDirectAgent(BaseAgent):
    """One chat-completion request per task, exactly as AgentIF's prediction stage makes it."""

    def __init__(
        self,
        logs_dir: Path,
        model_name: str | None = None,
        *args: Any,
        model_config: str | None = None,
        mode: str | None = None,
        upstream_root: str | None = None,
        **kwargs: Any,
    ):
        super().__init__(logs_dir, model_name, *args, **kwargs)
        if not model_config or not mode:
            raise ValueError(
                "agentif-direct needs kwargs model_config (upstream configs/<model>.yaml) and mode"
            )
        self.model_config = Path(model_config).expanduser()
        self.mode = mode
        self.upstream_root = Path(upstream_root).expanduser() if upstream_root else None

    @staticmethod
    def name() -> str:
        return "agentif-direct"

    def version(self) -> str:
        return f"{AGENT_VERSION}+agentif.1a117691"

    async def setup(self, environment: BaseEnvironment) -> None:
        return None

    async def run(self, instruction: str, environment: BaseEnvironment, context: AgentContext) -> None:
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        messages_file = self.logs_dir / "messages.json"
        await environment.download_file(MESSAGES_PATH, messages_file)
        messages = json.loads(messages_file.read_text(encoding="utf-8"))

        args = prediction_args(
            self.model_config, self.mode, self.logs_dir / "prediction_cache.pkl", self.upstream_root
        )
        prediction = load_prediction_module()
        result = await asyncio.to_thread(prediction.process_single_entry, {"input": messages}, args)

        record: dict[str, Any] = {
            "model_config": str(self.model_config),
            "mode": self.mode,
            "request": {
                k: v
                for k, v in vars(args).items()
                if k not in ("api_key", "cache", "input_dir", "output_dir")
            },
        }
        if "__failed__" in result:
            error = result["__failed__"] or ""
            record["prediction_failed"] = error[:2000]
            fatal = fatal_error_type(prediction, error)
            record["fatal"] = fatal.__name__ if fatal else None
            if fatal:
                self._write_record(record)
                raise fatal(f"fatal model API error (upstream aborts the run here): {error[:300]}")
            content = ""  # upstream scores a failed prediction as the empty reply
        else:
            output = result["output"]
            content = output["content"]
            record["output"] = {k: v for k, v in output.items() if k != "reasoning_content"}
            record["reasoning_chars"] = len(output.get("reasoning_content") or "")
        self._write_record(record)

        response_file = self.logs_dir / "response.txt"
        response_file.write_text(content, encoding="utf-8")
        await environment.upload_file(response_file, RESPONSE_PATH)

    def _write_record(self, record: dict) -> None:
        (self.logs_dir / "prediction.json").write_text(
            json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8"
        )
