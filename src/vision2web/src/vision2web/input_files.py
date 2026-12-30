"""Data integrity checks shared with the upstream runner. Keep imports stdlib-only."""

import hashlib
import json
from pathlib import Path


def sha256(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verified_files(project: Path, task_id: str) -> dict[str, str]:
    """Verify the full inventory, including workflow, before running either harness."""
    if not project.is_dir() or project.is_symlink():
        raise ValueError(f"Missing or linked project directory: {task_id}")
    files = {}
    for path in sorted(project.rglob("*")):
        if path.is_symlink():
            raise ValueError(f"Unexpected symlink: {path}")
        if path.is_file() and path.name != ".DS_Store" and not path.name.startswith("._"):
            files[path.relative_to(project).as_posix()] = sha256(path)
    pins = Path(__file__).parent / "data/input-sha256.json"
    expected = json.loads(pins.read_text())
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    if digest != expected.get(task_id):
        raise ValueError(
            f"Input files differ from pinned archive for {task_id}. "
            "Re-extract on a case-sensitive filesystem."
        )
    return files
