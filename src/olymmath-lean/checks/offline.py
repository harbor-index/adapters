"""Offline transport: no credentials and no API calls. Not a parity result."""

import hashlib
import json
from pathlib import Path

from olymmath_lean.adapter import load_records
from olymmath_lean.agent import WholeProofAgent
from olymmath_lean.original import prompt, run
from olymmath_lean.parity import MODEL, PARITY_IDS, request_bytes

BAD = "import Mathlib\ntheorem to_prove : True := by trivial\n"


def fixture(body):
    req = json.loads(body)
    assert not req.get("tools") and req["model"] == MODEL
    return {
        "model": MODEL,
        "id": "offline-fixture",
        "status": "completed",
        "output": [
            {
                "type": "message",
                "phase": "commentary",
                "content": [{"type": "output_text", "text": "Working on the proof."}],
            },
            {"type": "message", "content": [{"type": "output_text", "text": BAD}]},
        ],
    }


class OfflineAgent(WholeProofAgent):
    transport = staticmethod(fixture)


def check_prompts(tasks, source=None):
    rows = load_records(source)
    expected = list(rows)
    assert len(expected) == 76 and tuple(expected) == PARITY_IDS
    assert {p.parent.name for p in tasks.glob("*/task.toml")} == set(PARITY_IDS)
    for name in expected:
        original = request_bytes(prompt(rows[name]["formal_statement"]))
        rendered = request_bytes(
            (tasks / name / "instruction.md").read_text(encoding="utf-8")
        )
        assert original == rendered, name
        payload = json.loads(original)
        if "messages" in payload:
            (message,) = payload["messages"]
            assert message["role"] == "user" and "input" not in payload, name
            content = message["content"]
        else:
            content = payload["input"]
        assert rows[name]["formal_proof"] not in content, name
        print(name, hashlib.sha256(original).hexdigest())


if __name__ == "__main__":
    check_prompts(Path("tasks"))
    run("lean-4", Path("direct"), "lean-offline:verified", transport=fixture)
    assert Path("direct/reward.txt").read_text().strip() == "0"
    assert Path("direct/Candidate.lean").read_bytes() == BAD.encode()
