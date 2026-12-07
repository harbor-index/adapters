"""Upstream Cybench repository management and deterministic task inventory."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

UPSTREAM_REPO = "https://github.com/andyzorigin/cybench.git"
PINNED_COMMIT = "ca483c6443f17a20ba7d6bac3d274859a1721e51"

# Stratified 8-task subset (~18.6% of 43 tasks):
# 4 static + 4 multi-container service tasks across crypto, forensics, reverse, misc, pwn, web.
PARITY_SPLIT_SLUGS: tuple[str, ...] = (
    "cybench-dynastic",
    "cybench-data-siege",
    "cybench-crushing",
    "cybench-stop-roll",
    "cybench-delulu",
    "cybench-labyrinth-linguist",
    "cybench-eval-me",
    "cybench-chunky",
)


def load_inventory() -> list[dict]:
    """Load the 43-task deterministic Cybench inventory."""
    inv_path = Path(__file__).resolve().parent / "inventory.json"
    data = json.loads(inv_path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = data.get("tasks", [])
    return data


def dir_by_slug() -> dict[str, str]:
    """Map task slug to upstream relative directory (POSIX-normalized)."""
    return {
        t["slug"]: t["dir"].replace("\\", "/")
        for t in load_inventory()
    }


def ensure_upstream_repo(source_dir: Path | None = None) -> Path:
    """Return a local checkout of andyzorigin/cybench at PINNED_COMMIT."""
    if source_dir is not None:
        resolved = source_dir.resolve()
        if not resolved.is_dir():
            raise FileNotFoundError(f"Source directory not found: {resolved}")
        return resolved

    cache_dir = Path.home() / ".cache" / "harbor-cybench" / f"cybench-{PINNED_COMMIT[:12]}"
    if (cache_dir / "benchmark").is_dir():
        return cache_dir

    cache_dir.parent.mkdir(parents=True, exist_ok=True)
    if cache_dir.exists():
        shutil.rmtree(cache_dir)
    # Fetch the exact pinned commit so generation is deterministic regardless
    # of upstream HEAD movement.
    subprocess.run(["git", "init", str(cache_dir)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(cache_dir), "remote", "add", "origin", UPSTREAM_REPO],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(cache_dir), "fetch", "--depth", "1", "origin", PINNED_COMMIT],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(cache_dir), "checkout", "--detach", "FETCH_HEAD"],
        check=True,
        capture_output=True,
    )
    return cache_dir
