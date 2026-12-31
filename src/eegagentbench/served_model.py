"""Log which model the API actually serves for the parity configuration.

A provider can point a model name at a newer snapshot without notice. Run this
at the start and at the end of every parity run, on both sides:

    uv run python served_model.py --label "original run1 start" --log parity-served-model.jsonl

It sends one short request with the upstream client and the settings of
parity_agent.yaml, and appends the configured name and the `model` field of the
response to the log.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import eeg_agent_bench.agents.adapters  # noqa: F401  (registers the adapters)
from eeg_agent_bench.agents.base import AgentAdapterFactory
from eeg_agent_bench.config import AgentConfig

HERE = Path(__file__).resolve().parent


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--label", required=True, help="for example: harbor run2 end")
    parser.add_argument("--log", type=Path, default=HERE / "parity-served-model.jsonl")
    parser.add_argument("--agent-config", type=Path, default=HERE / "parity_agent.yaml")
    args = parser.parse_args()

    config = AgentConfig.from_yaml(str(args.agent_config))
    client = AgentAdapterFactory.create(config)._get_client()
    response = client.chat.completions.create(
        model=config.model, messages=[{"role": "user", "content": "Reply with OK."}],
        temperature=0, max_tokens=8,
    )
    entry = {"time_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "label": args.label,
             "base_url": config.base_url, "configured_model": config.model, "served_model": response.model}
    with args.log.open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
    print(json.dumps(entry))


if __name__ == "__main__":
    main()
