"""Read CL-bench Life's tasks from its Hugging Face repository.

The file is downloaded when tasks are generated and checked against its SHA-256. Its
license asks for the notice in task-template/environment/LICENSE.txt in every copy.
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

COMMIT = "cd2589fab8ed0af47b2c96b4e104478d72560ebe"
DATA = "CL-bench Life.jsonl"
DATA_URL = f"https://huggingface.co/datasets/tencent/CL-bench-Life/resolve/{COMMIT}/CL-bench%20Life.jsonl"
SHA256 = {DATA: "4a10701a74bc9e53a84136e1ab0c5aa06989bbaf04a03ca6db6f6b3f17eaac34"}


@dataclass(frozen=True)
class Task:
    task_id: str  # a UUID
    category: str
    subcategory: str
    messages: tuple[tuple[str, str], ...]  # (role, content); the last one is the user's
    rubrics: tuple[str, ...]
    line: str  # the row as it is in the file


def read_upstream(name: str, folder: Path | None = None) -> bytes:
    """Return a file of the pinned commit from a local folder, the cache or Hugging Face."""

    def matches(data: bytes) -> bool:
        return hashlib.sha256(data).hexdigest() == SHA256[name]

    if folder is not None:
        data = (Path(folder) / name).read_bytes()
        if not matches(data):
            raise ValueError(f"{name} in {folder} is not the version at commit {COMMIT}")
        return data

    cache_root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cached = cache_root / "harbor-clbench-life" / COMMIT / name
    if cached.is_file() and matches(data := cached.read_bytes()):
        return data

    try:
        with urllib.request.urlopen(DATA_URL, timeout=120) as response:
            data = response.read()
    except http.client.HTTPException as e:  # such as a connection that breaks off
        raise OSError(f"could not download {name}: {e!r}") from e
    if not matches(data):
        raise ValueError(f"the download of {name} does not match commit {COMMIT}")
    cached.parent.mkdir(parents=True, exist_ok=True)
    partial = cached.with_name(cached.name + ".partial")
    partial.write_bytes(data)
    partial.replace(cached)
    return data


def build_task(line: str) -> Task:
    row = json.loads(line)
    task_id = row["metadata"]["task_id"]
    messages = tuple((m["role"], m["content"]) for m in row["messages"])
    rubrics = tuple(row["rubrics"])
    if not re.fullmatch(r"[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", task_id):
        raise ValueError(f"not a task ID: {task_id!r}")
    if not messages or messages[-1][0] != "user" or not {role for role, _ in messages} <= {"user", "assistant"}:
        raise ValueError(f"task {task_id}: the conversation does not end with the user")
    if not all(content.strip() for _, content in messages):
        raise ValueError(f"task {task_id}: a message is empty")
    if not rubrics or not all(isinstance(r, str) and r.strip() for r in rubrics):
        raise ValueError(f"task {task_id}: a rubric is missing")
    metadata = row["metadata"]
    return Task(task_id, metadata["context_category"], metadata["context_subcategory"], messages, rubrics, line)


def load_tasks(folder: Path | None = None) -> list[Task]:
    """Return all tasks in upstream's order."""
    lines = read_upstream(DATA, folder).decode("utf-8").split("\n")
    tasks = [build_task(line) for line in lines if line.strip()]
    if len({t.task_id[:8] for t in tasks}) != len(tasks):
        raise ValueError(f"two task IDs in {DATA} start with the same 8 characters")
    return tasks
