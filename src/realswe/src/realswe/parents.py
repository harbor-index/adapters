"""Parent-dataset (SWE-bench Verified / SWE-bench Pro) wiring and digest pins.

RealSWE ships no gold patches or test specs in its own repository; each of its
381 instance_ids maps 1:1 to a pinned parent row in SWE-bench Verified (121) or
SWE-bench Pro (260). This module loads (and caches when absent) the pinned
HuggingFace parquet splits and resolves the bundled 381/381 Docker Hub digest
pins (``digest_pins.json``).
"""

from __future__ import annotations

import ast
import json
import urllib.request
from pathlib import Path

# Pinned parent revisions from RealSWE-framework/data/manifest.yaml.
VERIFIED_DATASET = "SWE-bench/SWE-bench_Verified"
VERIFIED_REVISION = "91aa3ed51b709be6457e12d00300a6a596d4c6a3"
VERIFIED_HF_URL = (
    f"https://huggingface.co/datasets/{VERIFIED_DATASET}/resolve/"
    f"{VERIFIED_REVISION}/data/test-00000-of-00001.parquet"
)

PRO_DATASET = "ScaleAI/SWE-bench_Pro"
PRO_REVISION = "7ab5114912baf22bb098818e604c02fe7ad2c11f"
PRO_HF_URL = (
    f"https://huggingface.co/datasets/{PRO_DATASET}/resolve/"
    f"{PRO_REVISION}/data/test-00000-of-00001.parquet"
)

VERIFIED_PARQUET = f"swebench_verified-{VERIFIED_REVISION[:12]}.parquet"
PRO_PARQUET = f"swebench_pro-{PRO_REVISION[:12]}.parquet"


def default_parents_cache_dir() -> Path:
    return Path.home() / ".cache" / "harbor-realswe" / "parents"


def _load_parquet_rows(path: Path) -> list[dict]:
    import pyarrow.parquet as pq  # local import keeps CLI --help fast

    return pq.read_table(path).to_pylist()


def _download_file(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "harbor-realswe-adapter/0.1"})
    with urllib.request.urlopen(req, timeout=180) as resp:  # noqa: S310
        tmp.write_bytes(resp.read())
    tmp.replace(dest)


def parse_test_list(raw) -> list[str]:
    """Decode a parent FAIL_TO_PASS/PASS_TO_PASS field to a list of strings.

    Verified ships JSON or Python-literal lists; Pro ships JSON lists.
    """
    if raw is None:
        return []
    if isinstance(raw, list):
        return [str(x) for x in raw]
    text = str(raw).strip()
    if not text or text == "[]":
        return []
    try:
        val = json.loads(text)
        if isinstance(val, list):
            return [str(x) for x in val]
    except (ValueError, TypeError):
        pass
    try:
        val = ast.literal_eval(text)
        if isinstance(val, list):
            return [str(x) for x in val]
    except (ValueError, SyntaxError):
        pass
    return []


def load_parents(
    parents_dir: Path | None = None, *, allow_download: bool = True
) -> dict[str, dict]:
    """Load parent specs keyed by instance_id (auto-downloads pinned parquets if needed)."""
    base = (
        parents_dir.resolve()
        if parents_dir is not None
        else default_parents_cache_dir()
    )
    specs: dict[str, dict] = {}
    for source, dataset, revision, fname, url in (
        (
            "swebench_verified",
            VERIFIED_DATASET,
            VERIFIED_REVISION,
            VERIFIED_PARQUET,
            VERIFIED_HF_URL,
        ),
        (
            "swebench_pro",
            PRO_DATASET,
            PRO_REVISION,
            PRO_PARQUET,
            PRO_HF_URL,
        ),
    ):
        path = base / fname
        if not path.is_file():
            if not allow_download:
                raise FileNotFoundError(
                    f"parent parquet missing: {path} "
                    f"(fetch {dataset}@{revision} into {base})"
                )
            _download_file(url, path)
        for row in _load_parquet_rows(path):
            iid = row.get("instance_id")
            if iid and iid not in specs:
                specs[iid] = {
                    "source": source,
                    "dataset": dataset,
                    "revision": revision,
                    "row": row,
                }
    return specs


def spec_for(specs: dict[str, dict], row: dict) -> dict:
    """Return the normalized verifier spec for a RealSWE bench row (fail loudly)."""
    iid = row["instance_id"]
    if iid not in specs:
        raise KeyError(f"no parent spec for {iid} (source={row.get('source')})")
    entry = specs[iid]
    prow = entry["row"]
    if prow.get("base_commit") != row.get("base_commit"):
        raise ValueError(
            f"base_commit mismatch for {iid}: bench={row.get('base_commit')} "
            f"parent={prow.get('base_commit')}"
        )
    patch = prow.get("patch") or ""
    if not patch.strip():
        raise ValueError(f"empty gold patch for {iid}")
    if entry["source"] == "swebench_verified":
        return {
            "source": "swebench_verified",
            "instance_id": iid,
            "repo": row["repo"],
            "base_commit": row["base_commit"],
            "patch": patch,
            "test_patch": prow.get("test_patch") or "",
            "fail_to_pass": parse_test_list(prow.get("FAIL_TO_PASS")),
            "pass_to_pass": parse_test_list(prow.get("PASS_TO_PASS")),
            "version": str(prow.get("version") or ""),
            "difficulty": str(prow.get("difficulty") or ""),
        }
    return {
        "source": "swebench_pro",
        "instance_id": iid,
        "repo": row["repo"],
        "base_commit": row["base_commit"],
        "patch": patch,
        "test_patch": prow.get("test_patch") or "",
        "fail_to_pass": parse_test_list(prow.get("fail_to_pass")),
        "pass_to_pass": parse_test_list(prow.get("pass_to_pass")),
        "before_repo_set_cmd": prow.get("before_repo_set_cmd") or "",
        "selected_test_files_to_run": parse_test_list(
            prow.get("selected_test_files_to_run")
        ),
        "repo_language": str(prow.get("repo_language") or "python").lower(),
        "dockerhub_tag": prow.get("dockerhub_tag") or "",
        "issue_specificity": str(prow.get("issue_specificity") or ""),
        "issue_categories": str(prow.get("issue_categories") or ""),
    }


def find_digest_pins(pins_path: Path | None = None) -> dict[str, dict]:
    """Load the 381/381 Docker Hub digest pins bundled inside the package."""
    path = (
        pins_path
        if pins_path is not None
        else Path(__file__).resolve().parent / "digest_pins.json"
    )
    if not path.is_file():
        raise FileNotFoundError(f"digest pins missing: {path}")
    entries = json.loads(path.read_text(encoding="utf-8"))
    return {e["instance_id"]: e for e in entries}
