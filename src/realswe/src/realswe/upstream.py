"""Upstream RealSWE and SWE-bench Pro script repository management."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

UPSTREAM_REPO = "https://github.com/gyuhyeong-k/RealSWE.git"
PINNED_COMMIT = "24bdd4af6b11a1fa1325c1e30f0fc8e607bac29e"
BENCH_REL_PATH = "RealSWE-bench/tasks.jsonl"

# Official ScaleAI SWE-bench Pro run_scripts (run_script.sh + parser.py per instance).
PRO_SCRIPTS_REPO = "https://github.com/scaleapi/SWE-bench_Pro-os.git"
PRO_SCRIPTS_COMMIT = "66f92766bba642462d4bbe5479e83f91f9211862"

# Stratified parity subset: 19 tasks = 5.0% of 381 (within 5-10% guidance).
PARITY_FRACTION = 0.05


def load_inventory(upstream: Path) -> list[dict]:
    """Load the 381-task inventory from ``RealSWE-bench/tasks.jsonl``."""
    bench = upstream / BENCH_REL_PATH
    if not bench.is_file():
        raise FileNotFoundError(f"bench file not found: {bench}")
    return [
        json.loads(line)
        for line in bench.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _head_is_pinned(repo: Path, expected_commit: str = PINNED_COMMIT) -> bool:
    """True only when `repo` HEAD matches `expected_commit` and tree is clean."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if out.returncode != 0 or (out.stdout or "").strip() != expected_commit:
            return False
        status = subprocess.run(
            ["git", "-C", str(repo), "status", "--porcelain"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except Exception:
        return False
    return status.returncode == 0 and not (status.stdout or "").strip()


def _shallow_fetch_pinned(cache_dir: Path, repo_url: str, commit: str) -> Path:
    if cache_dir.exists():
        shutil.rmtree(cache_dir, ignore_errors=True)
    cache_dir.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["git", "init", str(cache_dir)], check=True, capture_output=True)
    subprocess.run(
        ["git", "-C", str(cache_dir), "remote", "add", "origin", repo_url],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(cache_dir), "fetch", "--depth", "1", "origin", commit],
        check=True,
    )
    subprocess.run(
        ["git", "-C", str(cache_dir), "checkout", "--detach", "FETCH_HEAD"],
        check=True,
        capture_output=True,
    )
    return cache_dir


def ensure_upstream_repo(source_dir: Path | None = None) -> Path:
    """Return a local checkout of gyuhyeong-k/RealSWE at PINNED_COMMIT."""
    if source_dir is not None:
        resolved = source_dir.resolve()
        if not resolved.is_dir():
            raise FileNotFoundError(f"Source directory not found: {resolved}")
        if not _head_is_pinned(resolved, PINNED_COMMIT):
            raise RuntimeError(
                f"--source-dir {resolved} is not at pinned commit "
                f"{PINNED_COMMIT} (or tree is dirty); refusing to generate "
                "from an unverified checkout."
            )
        return resolved

    cache_dir = (
        Path.home() / ".cache" / "harbor-realswe" / f"RealSWE-{PINNED_COMMIT[:12]}"
    )
    if (cache_dir / BENCH_REL_PATH).is_file() and _head_is_pinned(
        cache_dir, PINNED_COMMIT
    ):
        return cache_dir
    return _shallow_fetch_pinned(cache_dir, UPSTREAM_REPO, PINNED_COMMIT)


def ensure_pro_scripts_dir(pro_scripts_dir: Path | None = None) -> Path:
    """Return the official SWE-bench Pro `run_scripts/` directory."""
    if pro_scripts_dir is not None:
        resolved = pro_scripts_dir.resolve()
        if (resolved / "run_scripts").is_dir():
            return resolved / "run_scripts"
        if resolved.is_dir():
            return resolved
        raise FileNotFoundError(f"Pro scripts directory not found: {resolved}")

    cache_dir = (
        Path.home()
        / ".cache"
        / "harbor-realswe"
        / f"SWE-bench_Pro-os-{PRO_SCRIPTS_COMMIT[:12]}"
    )
    if (cache_dir / "run_scripts").is_dir() and _head_is_pinned(
        cache_dir, PRO_SCRIPTS_COMMIT
    ):
        return cache_dir / "run_scripts"
    _shallow_fetch_pinned(cache_dir, PRO_SCRIPTS_REPO, PRO_SCRIPTS_COMMIT)
    scripts = cache_dir / "run_scripts"
    if not scripts.is_dir():
        raise FileNotFoundError(f"run_scripts/ missing in {cache_dir}")
    return scripts
