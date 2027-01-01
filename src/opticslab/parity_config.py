"""Prepare one paired run without contacting a model or printing credentials."""

import argparse
import json
import tomllib
from pathlib import Path

import yaml


def prepare(dataset: Path, model: str, smoke: bool):
    expected = {"t7-01", "t8-01", "t10-01", "t19-01", "t10-05"}
    if not smoke:
        expected.update({"t10-09", "t10-13", "t19-05", "t19-09", "t19-13"})
    if {p.name for p in dataset.iterdir() if p.is_dir()} != expected:
        raise ValueError("Generate the matching split in an empty directory")
    ids = []
    for name in sorted(expected):
        task = tomllib.loads((dataset / name / "task.toml").read_text())
        if task["task"]["name"] != f"opticslab/{name}":
            raise ValueError(f"Unexpected task name in {name}")
        ids.append(task["metadata"]["upstream_id"])
    if len(set(ids)) != len(ids):
        raise ValueError("Duplicate native task ID")
    config = yaml.safe_load(Path(__file__).with_name("run_opticslab.yaml").read_text())
    config["retry"]["max_retries"] = 1
    config["agents"] = [
        {"import_path": "parity_agent:OpticsLabAgent", "model_name": model}
    ]
    config["datasets"] = [{"path": str(dataset.resolve())}]
    return config, ids


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("model")
    parser.add_argument("output", type=Path)
    parser.add_argument("--smoke", action="store_true")
    args = parser.parse_args()
    config, ids = prepare(args.dataset, args.model, args.smoke)
    with args.output.open("x") as stream:
        json.dump(config, stream, indent=2)
    print(",".join(ids))
