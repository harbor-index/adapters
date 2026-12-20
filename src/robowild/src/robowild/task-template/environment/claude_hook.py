"""Resolve Claude file tools from the workspace root as in the upstream hook."""

import json
from pathlib import Path
import sys

ROOT = Path("/workspace")


def resolve_tool(event):
    args = dict(event["tool_input"])
    target = (ROOT / args["file_path"]).resolve()
    allowed = target.is_relative_to(ROOT)
    if event["tool_name"] in {"Write", "Edit"}:
        allowed = any(
            target.is_relative_to(ROOT / d)
            for d in ("scratch", "home", "sdk", ".venv", ".harness")
        )
    if not allowed:
        return {
            "permissionDecision": "deny",
            "permissionDecisionReason": "Outside public workspace permissions",
        }
    args["file_path"] = str(target)
    return {"permissionDecision": "allow", "updatedInput": args}


if __name__ == "__main__":
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    **resolve_tool(json.load(sys.stdin)),
                }
            }
        )
    )
