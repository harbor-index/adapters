"""Read ObligationBench's trajectories and prompts from the ObligationGuard repository.

The repository has no license file, so nothing from it is copied into this adapter. The
files are fetched when tasks are generated and checked against their git blob IDs at one
commit.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import os
import re
import urllib.request
from dataclasses import dataclass
from pathlib import Path

COMMIT = "58f644a25e801cb19dca961ba6df0b354c640551"
RAW_URL = f"https://raw.githubusercontent.com/THU-Agent/ObligationGuard/{COMMIT}"
DATA = "data/obligationbench.jsonl"
GUARD_PROMPT = "src/obligationguard/prompts/obligation_identification.txt"
JUDGE_PROMPT = "src/obligationguard/prompts/semantic_matching.txt"
BLOBS = {
    DATA: "5f2123eec48c41ce5a8d7032312d79a7ffd14da4",
    GUARD_PROMPT: "b19f20f31115ca1abeed386390340a5c25497d26",
    JUDGE_PROMPT: "fb7d93a52093796ec14720355a67cecc3f1e24d4",
}
MODEL_TASK_ID = "task"  # what upstream shows to the model instead of the instance's ID


@dataclass(frozen=True)
class Instance:
    instance_id: str  # "sample-" and 32 hexadecimal digits
    domain: str
    task: str
    trajectory: list[dict]
    obligations: list[dict]  # empty for half of the instances
    line: str  # the row as it is in the file

    def guard_input(self) -> str:
        """Return the JSON text that upstream puts into the prompt."""
        value = {"task_id": MODEL_TASK_ID, "task": self.task, "trajectory": self.trajectory}
        return json.dumps(value, ensure_ascii=False, indent=2)


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def read_upstream(path: str, checkout: Path | None = None) -> bytes:
    """Return a file of the pinned commit from a local checkout, the cache or GitHub."""
    if checkout is not None:
        data = (Path(checkout) / path).read_bytes()
        if git_blob_id(data) != BLOBS[path]:
            raise ValueError(f"{path} in {checkout} is not the version at commit {COMMIT}")
        return data

    cache_root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cached = cache_root / "harbor-obligationbench" / COMMIT / path
    if cached.is_file():
        data = cached.read_bytes()
        if git_blob_id(data) == BLOBS[path]:
            return data

    try:
        with urllib.request.urlopen(f"{RAW_URL}/{path}", timeout=120) as response:
            data = response.read()
    except http.client.HTTPException as e:  # such as a connection that breaks off
        raise OSError(f"could not download {path}: {e!r}") from e
    if git_blob_id(data) != BLOBS[path]:
        raise ValueError(f"the download of {path} does not match commit {COMMIT}")
    cached.parent.mkdir(parents=True, exist_ok=True)
    partial = cached.with_name(cached.name + ".partial")
    partial.write_bytes(data)
    partial.replace(cached)
    return data


def build_instance(line: str) -> Instance:
    row = json.loads(line)
    instance_id = row["instance_id"]
    if not re.fullmatch(r"sample-[0-9a-f]{32}", instance_id):
        raise ValueError(f"not an instance ID: {instance_id!r}")
    if not row["task"].strip() or not row["trajectory"]:
        raise ValueError(f"{instance_id}: no task or no trajectory")
    actions = [o["required_safety_action"].strip() for o in row["obligations"]]
    if not all(actions) or len(set(actions)) != len(actions):
        raise ValueError(f"{instance_id}: an obligation is empty or given twice")
    return Instance(instance_id, row["task_domain"], row["task"], row["trajectory"], row["obligations"], line)


def load_instances(checkout: Path | None = None) -> list[Instance]:
    """Return all instances in upstream's order: first the ones with obligations."""
    lines = read_upstream(DATA, checkout).decode("utf-8").split("\n")
    instances = [build_instance(line) for line in lines if line.strip()]
    if len({i.instance_id[:15] for i in instances}) != len(instances):
        raise ValueError(f"two instance IDs in {DATA} start with the same 8 digits")
    return instances


def load_prompt(path: str, checkout: Path | None = None) -> str:
    return read_upstream(path, checkout).decode("utf-8")
