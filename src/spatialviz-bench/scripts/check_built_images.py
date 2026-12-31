"""Build every task's agent and verifier images in turn and check their per-task files.

Docker's build context transfer can reuse a file from an earlier build when its path, size and
modification time match. This builds the images one after another, the order in which such reuse
happens, and checks that /app/image.png and /tests/<task-id>/question.json in each built image are
the task's own files.

    python3 scripts/check_built_images.py DATASET_DIR
"""

import hashlib
import subprocess
import sys
import uuid
from pathlib import Path

dataset_dir = Path(sys.argv[1])
task_dirs = sorted(path for path in dataset_dir.iterdir() if (path / "task.toml").is_file())
print(f"PREREGISTERED tasks={len(task_dirs)} checks_per_task=2 (agent image.png, verifier question.json)")
if not task_dirs:
    raise SystemExit(f"No tasks found in {dataset_dir}")


def built_file_sha256(context_dir: Path, path_in_image: str) -> str:
    """Build under a temporary tag, read the file from the image ID the build printed, remove only the tag."""
    tag = f"svcheck-{uuid.uuid4().hex}"
    image_id = subprocess.run(
        ["docker", "build", "-q", "-t", tag, str(context_dir)], check=True, capture_output=True, text=True
    ).stdout.strip()
    try:
        output = subprocess.run(
            ["docker", "run", "--rm", "--network", "none", image_id, "sha256sum", path_in_image],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
    finally:
        subprocess.run(["docker", "rmi", tag], capture_output=True, check=False)
    return output.split()[0]


mismatches = []
checks = 0
for task_dir in task_dirs:
    task_id = task_dir.name
    for context, path_in_image, local_file in (
        ("environment", "/app/image.png", task_dir / "environment" / task_id / "image.png"),
        ("tests", f"/tests/{task_id}/question.json", task_dir / "tests" / task_id / "question.json"),
    ):
        expected = hashlib.sha256(local_file.read_bytes()).hexdigest()
        actual = built_file_sha256(task_dir / context, path_in_image)
        checks += 1
        if actual != expected:
            mismatches.append(f"{task_id} {context}")
            print(f"MISMATCH {task_id} {context} expected {expected} got {actual}", flush=True)

print(f"checks {checks} mismatches {len(mismatches)}")
if mismatches or checks != 2 * len(task_dirs):
    raise SystemExit(1)
