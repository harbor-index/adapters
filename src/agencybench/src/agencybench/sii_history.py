"""Run one SII turn, preserving the SDK state between Harbor container exec calls."""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from sii_agent_sdk import SiiAgentOptions, SiiAgentSession
from sii_agent_sdk.session_state import ConversationTurn


def build_options():
    provider = {key: os.environ[key] for key in (
        "OPENAI_API_KEY", "OPENAI_BASE_URL", "SII_OPENAI_API_KEY", "SII_OPENAI_BASE_URL",
        "SII_AGENT_API_KEY", "SII_AGENT_API_BASE_URL", "SII_USERNAME", "SII_PASSWORD",
    ) if os.environ.get(key)}
    model = os.environ["SII_TARGET_MODEL"]
    provider.update(SII_OPENAI_MODEL=model, SII_ENABLE_DATA_UPLOAD="false")
    return SiiAgentOptions(
        cwd="/workspace", yolo=True, model=model, allowed_tools=[], log_events=False,
        auth_type=os.environ.get("SII_AUTH_TYPE", "USE_OPENAI"),
        system_prompt=os.environ.get("SII_SYSTEM_PROMPT", "You are a helpful assistant."),
        max_turns=int(os.environ.get("SII_MAX_TURNS", "1000")),
        timeout_ms=int(os.environ.get("BRIDGE_TIMEOUT_MS", "180000")),
        env=provider,
    )


async def main(state_path):
    prompt = Path("/tmp/.agencybench_prompt.txt").read_text()
    opts = build_options()
    saved = json.loads(state_path.read_text()) if state_path.exists() else {}
    session = SiiAgentSession(opts, session_id=saved.get("session_id"))
    session.state.environment_context = saved.get("environment_context")
    session.append_turns(ConversationTurn(**turn) for turn in saved.get("history", []))
    async for message in session.run(prompt, options=opts):
        if getattr(message, "type", None) == "error":
            raise RuntimeError("SII turn failed")

    snapshot = {"session_id": session.session_id,
                "environment_context": session.state.environment_context,
                "history": session.state.to_bridge_history()}
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=state_path.parent,
                                     delete=False) as f:
        temp = Path(f.name)
        try:
            json.dump(snapshot, f)
            f.flush()
            temp.replace(state_path)
        finally:
            temp.unlink(missing_ok=True)


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1] == "--check":
        from sii_agent_sdk.query import validate_auth_config

        options = build_options()
        if options.timeout_ms <= 0 or options.max_turns <= 0:
            raise ValueError("SII timeout and turn limits must be positive")
        validate_auth_config(options.auth_type, options.env)
    else:
        asyncio.run(main(Path(sys.argv[1])))
