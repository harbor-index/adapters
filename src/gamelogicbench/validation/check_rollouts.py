"""Compare effective Codex settings and user messages without printing private text."""
import argparse
from hashlib import sha256
import json
from pathlib import Path

from gamelogicbench.paired import read, require, single


def inspect(path):
    cli = set()
    contexts = set()
    messages = []
    settings = set()
    instructions = []
    with path.open() as stream:
        for line in stream:
            event = json.loads(line)
            payload = event["payload"]
            if event["type"] == "session_meta":
                cli.add((payload["cli_version"], payload["model_provider"]))
                instructions.append(payload["base_instructions"])
            elif event["type"] == "turn_context":
                contexts.add((payload["model"], payload["effort"], payload["cwd"]))
                settings.add(json.dumps({k: payload.get(k) for k in (
                    "approval_policy", "sandbox_policy", "personality", "summary",
                    "collaboration_mode", "permission_profile")}, sort_keys=True))
            elif event["type"] == "response_item" and payload.get("role") == "developer":
                for item in payload["content"]:
                    instructions.append(item["text"].replace("/installed-agent/codex-home/skills/",
                                                             "$CODEX_HOME/skills/").replace(
                                                                 "/geb/codex_home/skills/",
                                                                 "$CODEX_HOME/skills/"))
            elif event["type"] == "response_item" and payload.get("role") == "user":
                for item in payload["content"]:
                    messages.append(sha256(item["text"].encode()).hexdigest())
    require(cli == {("0.144.1", "gateway")}, "Unexpected CLI or provider")
    require(contexts == {("gpt-5-mini", "high", "/workspace/game")}, "Turn context drift")
    return messages, settings, instructions


def audit(stage):
    start = read(stage / "start.json")
    for task in start["ids"]:
        native = single((stage / "original").glob(
            f"*/{task}/sample_0/solve/codex_sessions/**/rollout-*.jsonl"))
        harbor = single((stage / "harbor").glob(
            f"**/{task}__*/agent/sessions/**/rollout-*.jsonl"))
        prompts = [inspect(path) for path in (native, harbor)]
        require(prompts[0] == prompts[1], f"Different session settings or messages for {task}")
        require(start["lock"]["tasks"][task]["prompt"] in prompts[0][0],
                f"Missing full instruction for {task}")
    print(f"{stage.name}: verified {len(start['ids'])} pairs of Codex session logs")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", type=Path)
    audit(parser.parse_args().stage)
