"""Pinned upstream inputs, downloaded once and verified against their sha256."""

from __future__ import annotations

import hashlib
import json
import os
import urllib.request
from pathlib import Path

CODE_COMMIT = "2cc99952fff46419a2b48c242fc47237b3f6aa10"
DATA_REVISION = "3f928cdf98da18a467fc055711da32a08e083c5c"
CODE_URL = (
    f"https://raw.githubusercontent.com/UKPLab/arxiv2026-prefertripplan/{CODE_COMMIT}"
)
DATA_PATH = f"datasets/UKPLab/PreferTripPlan/resolve/{DATA_REVISION}"

SPLIT_SHA256 = {
    "test": "c4daeca75df3052346f6fb5bf1297cb92db1d56764125f6493a9ea4d34a2a74f",
    "test_large": "021249ca3a9a3a6bc2afda416cbba8acc945fa439e58b9ee5c942792bdeb350d",
}

# The evaluator and everything it imports.
EVALUATOR_SHA256 = {
    "LICENSE": "b132e8c8942660d3e0159a24884f01d3fcb5ff73acfc5d98234eb6d646ae45ef",
    "NOTICE.txt": "288da7eebfab46d82f7b48179b5d24cf6e38bb69052d2d48ccd9246002426cf1",
    "preferences.py": "302b351ec796f5348e08a16f0237d7d34ef78546f043c6dbe18c9a3a2c658201",
    "evaluation/eval.py": "95b0fa7355abdea64f80470d5fb8df0566aae8a76089aea907d4eaa85f0972d2",
    "evaluation/evaluate_preferences.py": "f64ea06fcb51b99dd268a4b69eb049e49f3f9c4093cce563323b77334db18f79",
    "evaluation/commonsense_constraint.py": "b03522c3e4984c9b8d63b84aed5a6fbe02fc740db93302cbbef416215dd806b9",
    "evaluation/hard_constraint.py": "f9c1cdf4f3f9ad69d430dd24eaaf4dca7a43048ce0dafbec37e899b96e58eaa6",
    "evaluation/convert_plans.py": "f5f722a607deedd4c0cf72e33b8a64b9cea0425820f1e03db6084260076ab1b4",
    "travelplanner-ports/tools/accommodations/apis.py": "3f4acac7ae2b5f1f32e83658ac068af46232fc770a463604cc424bada3338fb7",
    "travelplanner-ports/tools/attractions/apis.py": "1516d79fb5133ca7de367dbe8f846a71330841342ba06e20397a157a97079531",
    "travelplanner-ports/tools/flights/apis.py": "401874577fc9c1d10476ee906d1ec62bfc759e0925a8e509a4acfd1bc116ebb2",
    "travelplanner-ports/tools/googleDistanceMatrix/apis.py": "594a29f4e494c377d9ad9fb57c9d15b9d6a45e9e1a903d93bb62cb5c1f8716be",
    "travelplanner-ports/tools/restaurants/apis.py": "8d5ade9c5615f1e524d35b30eed9e30b4c11cc5c9af86ba3f485fba51bc99d74",
    "travelplanner-ports/utils/func.py": "7f3f0ff0558fae1a2d1ad714d9d6503048ca1d4bc1c9e1dcada18f73b02dbf3c",
}

# The agentic planner's database tools, copied into the agent's image.
TOOLS_SHA256 = {
    "plan-generation/agentic/db_tools.py": "d4637385bbb7f065b491a36263925512b081754cf5074db0b2a0b92f43d06156",
    "plan-generation/agentic/schemas.py": "086c35a7af09a55caf7bf7e9700f05a6bc2d3a92ce12d0b6135fa87e3b42e8e4",
}


def cache_dir() -> Path:
    base = os.environ.get("PREFERTRIPPLAN_CACHE")
    return Path(base) if base else Path.home() / ".cache" / "harbor-prefertripplan"


def fetch(url: str, sha256: str) -> bytes:
    """Return the file behind url, from the cache when its hash matches."""
    path = cache_dir() / sha256
    if path.is_file():
        data = path.read_bytes()
        if hashlib.sha256(data).hexdigest() == sha256:
            return data
    with urllib.request.urlopen(url, timeout=120) as response:
        data = response.read()
    digest = hashlib.sha256(data).hexdigest()
    if digest != sha256:
        raise ValueError(f"{url} has sha256 {digest}, expected {sha256}")
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(f".{os.getpid()}")
    partial.write_bytes(data)
    partial.replace(path)
    return data


def code_files(manifest: dict[str, str]) -> dict[str, bytes]:
    return {
        name: fetch(f"{CODE_URL}/{name}", sha256) for name, sha256 in manifest.items()
    }


def endpoint() -> str:
    return os.environ.get("HF_ENDPOINT", "https://huggingface.co").rstrip("/")


def load_split(split: str) -> list[dict]:
    data = fetch(
        f"{endpoint()}/{DATA_PATH}/prefertripplan_{split}.jsonl", SPLIT_SHA256[split]
    )
    return [
        json.loads(line) for line in data.decode("utf-8").split("\n") if line.strip()
    ]
