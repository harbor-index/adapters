import hashlib
import json
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

HOME = Path(__file__).resolve().parent
IDS = (HOME.parent / "src/swe_rpg/parity_task_ids.txt").read_text().splitlines()
MODEL = "devin/deepseek-v4-1-flash-1017"
VERSION = "2.1.346"
URL = "http://127.0.0.1:18429"
PINS = {
    "data/benchmark.jsonl": "90c3f55fe74a111daad93d017d38a834136411678f0f9b03e0193cd076ef35a2",
    "evaluation/evaluate_docker.py": "2eba96d68ce9166160d492331f311803b9f72f5c52677f09f65efef224d63f72",
    "evaluation/evaluate_modal.py": "6b2de7be904b9152fe733758629d72f576256d5f5a83e6fcd024f9b27196f350",
}


def gateway():
    url = os.environ["PARITY_GATEWAY_URL"].rstrip("/")
    parsed = urlsplit(url)
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost", "::1"}:
        raise ValueError("Expected an HTTP loopback gateway")
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path:
        raise ValueError("Supply an origin without credentials or path")
    return url


def inputs():
    upstream = Path(os.environ["UPSTREAM"]).resolve()
    for name, digest in PINS.items():
        if hashlib.sha256((upstream / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Unexpected upstream file: {name}")
    sys.path.insert(1, str(upstream / "evaluation"))
    with (upstream / "data/benchmark.jsonl").open() as f:
        rows = {
            r["instance_id"].lower(): r for r in map(json.loads, f) if r["instance_id"].lower() in IDS
        }
    if len(rows) != 16 or set(rows) != set(IDS):
        raise ValueError("Unexpected parity subset")
    return rows


if __name__ == "__main__":
    instances = inputs()
    import run_agent

    root = Path(os.environ["PARITY_TASKS"])
    for key, instance in instances.items():
        if run_agent.build_instruction(instance) != (root / key / "instruction.md").read_text():
            raise ValueError(key)
    print("Verified the pinned dataset, two upstream evaluators and all 16 prompts.")
