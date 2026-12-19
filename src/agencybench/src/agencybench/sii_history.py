"""Run one SII turn, preserving the SDK state between Harbor container exec calls."""
import asyncio
import json
import os
import sys
import tempfile
from pathlib import Path

from sii_agent_sdk import SiiAgentOptions, SiiAgentSession
from sii_agent_sdk.session_state import ConversationTurn


async def main(state_path):
    prompt = Path("/tmp/.agencybench_prompt.txt").read_text()
    opts = SiiAgentOptions(
        cwd="/workspace", yolo=True, model=os.environ["SII_TARGET_MODEL"],
        auth_type=os.environ.get("SII_AUTH_TYPE", "USE_OPENAI"),
        max_turns=int(os.environ.get("SII_MAX_TURNS", "1000")),
        env={"SII_ENABLE_DATA_UPLOAD": "false"},
    )
    saved = json.loads(state_path.read_text()) if state_path.exists() else {}
    session = SiiAgentSession(opts, session_id=saved.get("session_id"))
    session.state.environment_context = saved.get("environment_context")
    session.append_turns(ConversationTurn(**turn) for turn in saved.get("history", []))
    async for message in session.run(prompt, options=opts):
        if getattr(message, "type", None) == "error":
            raise RuntimeError("SII turn failed")
        print(message)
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
    asyncio.run(main(Path(sys.argv[1])))
