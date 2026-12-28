"""The codex harness: ALE's fork of the Codex CLI already in the image.

Its ``base_url`` must serve the OpenAI Responses API; the fork has no chat mode.
"""

from __future__ import annotations

import base64
import json
import re
from datetime import UTC, datetime
from pathlib import Path

from .image import AGENT_LOGS, CUA_MCP, CUA_URL, NODE, cli_argument

NAME = "codex"
PROVIDER = "openai"
DEFAULT_BASE_URL = "https://api.openai.com/v1"
# codex compacts its history before this many tokens; keep it at or below the model's real window.
# provider_options: extra keys for the model provider entry in codex's config.toml.
PARAMS = {"context_window": 256000, "provider_options": {}, "model_catalog": None}
HOME = r"C:\harbor\codex-home"
SESSIONS = (HOME + r"\sessions", AGENT_LOGS + r"\sessions")
_CLI = r"C:\Users\User\AppData\Roaming\npm\codex.cmd"
_KEY_VARIABLE = "ALE_CODEX_API_KEY"


def _model_catalog(model: dict, params: dict) -> str:
    """Use a caller-provided catalog entry for models unknown to the CLI."""
    entry = json.loads(Path(params["model_catalog"]).read_text(encoding="utf-8"))
    window = int(params["context_window"])
    entry.update(
        slug=model["name"],
        display_name=model["name"],
        description=model["name"],
        context_window=window,
        max_context_window=window,
        default_reasoning_level=model["effort"] or "medium",
    )
    return json.dumps({"models": [entry]}, ensure_ascii=False, indent=1)


def _config_toml(model: dict, params: dict) -> str:
    """config.toml as ALE writes it; the key stays in the environment (env_key)."""

    def q(value: str | bool | int) -> str:
        return json.dumps(value, ensure_ascii=False)

    lines = [f"model_context_window = {int(params['context_window'])}"]
    if params.get("model_catalog"):
        lines.append(
            f"model_catalog_json = {q(HOME.replace(chr(92), '/') + '/model_catalog.json')}"
        )
    if model["effort"]:
        lines.append(f"model_reasoning_effort = {q(model['effort'])}")
    lines += [
        'model_provider = "gateway"',
        "",
        "[mcp_servers.cua]",
        'type = "stdio"',
        f"command = {q(NODE.replace(chr(92), '/'))}",
        f"args = [{q(CUA_MCP.replace(chr(92), '/'))}]",
        f"env = {{ CUA_SERVER_URL = {q(CUA_URL)} }}",
        "",
        "[model_providers.gateway]",
        'name = "gateway"',
        f"base_url = {q(model['base_url'] or DEFAULT_BASE_URL)}",
        f"env_key = {q(_KEY_VARIABLE)}",
    ]
    options = params["provider_options"]
    if not isinstance(options, dict) or any(
        type(v) not in (str, bool, int) for v in options.values()
    ):
        raise ValueError(
            "harness_params.provider_options must map names to strings, booleans or integers"
        )
    for key, value in options.items():
        if (
            not isinstance(key, str)
            or not re.fullmatch(r"[A-Za-z0-9_-]+", key)
            or key in {"name", "base_url", "env_key"}
        ):
            raise ValueError(f"Invalid or reserved provider_options key: {key!r}")
        lines.append(f"{key} = {q(value)}")
    return "\n".join(lines) + "\n"


def files(model: dict, params: dict) -> dict[str, str]:
    """Config files to put on the VM before the run: {path: text}."""
    configs = {HOME + r"\config.toml": _config_toml(model, params)}
    if params.get("model_catalog"):
        configs[HOME + r"\model_catalog.json"] = _model_catalog(model, params)
    return configs


def command(model: dict, params: dict) -> tuple[str, dict[str, str]]:
    """The CLI invocation for one unattended run, and its environment."""
    argv = [
        f'"{_CLI}"',
        "exec",
        "--model",
        cli_argument(model["name"]),
        "--json",
        "--skip-git-repo-check",
        "--dangerously-bypass-approvals-and-sandbox",
    ]
    return " ".join(argv), {
        "CODEX_HOME": HOME,
        _KEY_VARIABLE: model["api_key"],
        "NO_COLOR": "1",
    }


def populate_context(logs_dir, model: dict, context, logger) -> None:
    """Token and cost totals and the ATIF trajectory, from the CLI's session files."""
    from harbor.agents.installed.codex import Codex

    try:
        export_screenshots(logs_dir / "sessions", logs_dir / "screenshots")
    except Exception as exc:  # noqa: BLE001 - the images are still inside the session files
        logger.warning("exporting codex screenshots failed: %s", exc)
    Codex(logs_dir=logs_dir, model_name=model["name"]).populate_context_post_run(
        context
    )


def _timestamp(value: str | None) -> datetime | None:
    try:
        stamp = datetime.fromisoformat(value)
    except (ValueError, TypeError):
        return None
    return stamp.astimezone(UTC) if stamp.tzinfo else None


def export_screenshots(sessions: Path, out: Path) -> int:
    """Every image the model was shown (cua screenshots, view_image), in the order it saw them.

    codex keeps each image only as a data URL inside its session rollout. They go to
    out/<n>_<HHMMSS UTC or unknown>_<tool>.<ext>, n counting from 001, plus index.json mapping
    each file to its call_id so it can be found in the trajectory.
    """
    calls: dict[str, str] = {}
    index = []
    for rollout in sorted(sessions.rglob("rollout-*.jsonl")):
        for line in rollout.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            item = row.get("payload") or {}
            if item.get("type") in ("function_call", "custom_tool_call"):
                calls[item.get("call_id")] = item.get("name") or "tool"
                continue
            if item.get("type") not in (
                "function_call_output",
                "custom_tool_call_output",
            ):
                continue
            output = item.get("output")
            for part in output if isinstance(output, list) else []:
                url = (
                    part.get("image_url")
                    if isinstance(part, dict) and part.get("type") == "input_image"
                    else None
                )
                m = re.match(r"data:image/(\w+);base64,(.*)", url or "", re.DOTALL)
                if not m:
                    continue
                tool = re.sub(
                    r"[^A-Za-z0-9_-]+", "-", calls.get(item.get("call_id"), "tool")
                )
                when = _timestamp(row.get("timestamp"))
                stamp = when.strftime("%H%M%S") if when else "unknown"
                name = f"{len(index) + 1:03d}_{stamp}_{tool}.{'jpg' if m.group(1) == 'jpeg' else m.group(1)}"
                out.mkdir(parents=True, exist_ok=True)
                (out / name).write_bytes(base64.b64decode(m.group(2)))
                index.append(
                    {
                        "file": name,
                        "time": when.isoformat(timespec="seconds") if when else None,
                        "tool": tool,
                        "call_id": item.get("call_id"),
                    }
                )
    if index:
        (out / "index.json").write_text(
            json.dumps(index, ensure_ascii=False, indent=1) + "\n", encoding="utf-8"
        )
    return len(index)
