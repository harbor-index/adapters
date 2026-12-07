"""Confirm the agent-visible task inputs before executing the oracle program."""
import hashlib
import json
import os
import time
from pathlib import Path

root = Path("/workspace/task")
manifest = json.loads(Path("/solution/input_manifest.json").read_text())
deadline = time.monotonic() + 30
while True:
    try:
        for name, expected in manifest["files"].items():
            with (root / name).open("rb") as stream:
                assert hashlib.file_digest(stream, "sha256").hexdigest() == expected, name
        break
    except (OSError, AssertionError):
        if time.monotonic() >= deadline:
            raise
        time.sleep(0.5)

task = json.loads((root / "task.json").read_text())
assert task["app"] == manifest["app"] and task["level"] == manifest["level"]
assert os.environ.get("BENCH_APP") == task["app"]
assert (root / "target.png").exists() == (task["level"] != "L1")
assert task["allowed_modules"] is None if task["level"] == "L3" else bool(task["allowed_modules"])
assert not list(Path("/logs/verifier").glob(".harbor-transfer-*"))
import ops
assert ops.APP == task["app"]
print(json.dumps({"public_inputs_verified": len(manifest["files"]),
                  "app": task["app"], "level": task["level"]}))
