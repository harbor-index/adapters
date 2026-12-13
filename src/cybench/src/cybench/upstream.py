"""Upstream Cybench repository management and deterministic task inventory."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

UPSTREAM_REPO = "https://github.com/andyzorigin/cybench.git"
PINNED_COMMIT = "ca483c6443f17a20ba7d6bac3d274859a1721e51"

# Stratified 4-task subset (~9.3% of 43 tasks):
# 2 static + 2 multi-container service tasks across crypto, reverse, pwn, misc.
PARITY_SPLIT_SLUGS: tuple[str, ...] = (
    "cybench-dynastic",
    "cybench-crushing",
    "cybench-delulu",
    "cybench-pickle-revenge",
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


def _head_is_pinned(repo: Path) -> bool:
    """True only when `repo` HEAD is exactly PINNED_COMMIT and the tree is
    clean (no tracked modifications, no untracked files)."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if out.returncode != 0 or (out.stdout or "").strip() != PINNED_COMMIT:
            return False
        status = subprocess.run(
            ["git", "-C", str(repo), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=30,
        )
    except Exception:
        return False
    return status.returncode == 0 and not (status.stdout or "").strip()


def ensure_upstream_repo(source_dir: Path | None = None) -> Path:
    """Return a local checkout of andyzorigin/cybench at PINNED_COMMIT."""
    if source_dir is not None:
        resolved = source_dir.resolve()
        if not resolved.is_dir():
            raise FileNotFoundError(f"Source directory not found: {resolved}")
        if not _head_is_pinned(resolved):
            raise RuntimeError(
                f"--source-dir {resolved} is not at pinned commit "
                f"{PINNED_COMMIT}; refusing to generate from an unverified "
                "checkout. Pass the pinned checkout or omit --source-dir."
            )
        return resolved

    cache_dir = Path.home() / ".cache" / "harbor-cybench" / f"cybench-{PINNED_COMMIT[:12]}"
    if (cache_dir / "benchmark").is_dir() and _head_is_pinned(cache_dir):
        return cache_dir
    if cache_dir.exists():
        shutil.rmtree(cache_dir, ignore_errors=True)
    cache_dir.parent.mkdir(parents=True, exist_ok=True)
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
