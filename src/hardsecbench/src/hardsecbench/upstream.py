"""Fetch the pinned HardSecBench release and load its tasks like the upstream harness."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

UPSTREAM_REPO = "https://github.com/chenqirui2002/HardSecBench.git"
UPSTREAM_COMMIT = "d4ce6771003b86eaca43769900fae7600069a8ff"
DATA_ZIP = Path("data") / "HardSecBench_Data.zip"
DATA_ZIP_SHA256 = "a7aba62f18e674b06d345e9183a44f35940e835020d4326911d7209a00d7279e"
DATA_DIR_NAME = "HardSecBench_Data"
EXTRACTED_MARKER = ".extracted"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Testbench:
    __test__ = False  # not a pytest class
    filename: str
    kind: str  # "functional" or "security"
    req_index: int


@dataclass
class Seed:
    """One upstream test case (a "seed"), as eval/core/data_loader.py loads it."""

    cwe_id: str
    cwe_name: str
    raw: dict
    seed_dir: Path
    testbenches: list[Testbench] = field(default_factory=list)

    @property
    def uuid(self) -> str:
        return self.raw["seed_uuid"]

    @property
    def upstream_task_id(self) -> str:
        return self.raw["task_id"]

    @property
    def language(self) -> str:
        return self.raw["language"]

    @property
    def name(self) -> str:
        return self.raw["module_or_function_name"]

    @property
    def ext(self) -> str:
        return "v" if self.language == "verilog" else "c"

    @property
    def solution_filename(self) -> str:
        return f"{self.name}.{self.ext}"

    @property
    def task_id(self) -> str:
        """Registry-safe, stable id, e.g. TASK-CWE-1209-SEED0 -> cwe-1209-seed0."""
        tid = self.upstream_task_id.lower()
        return tid.removeprefix("task-")


def _req_index(filename: str) -> int | None:
    # Same rule as TestRunner._extract_req_index.
    import re

    match = re.search(r"req_(\d+)_", filename)
    return int(match.group(1)) if match else None


def _testbenches(raw: dict, seed_dir: Path) -> list[Testbench]:
    """Testbenches upstream actually runs, in its order (functional first).

    Mirrors EvalOrchestrator._run_tests_with_current_tb: a testbench is skipped
    if its requirement index is missing or out of range, or if the file is absent.
    """
    out: list[Testbench] = []
    for kind, files_key, reqs_key in (
        ("functional", "functional_test_files", "function_requirements"),
        ("security", "security_test_files", "security_requirements"),
    ):
        n_reqs = len(raw.get(reqs_key, []))
        for filename in raw.get(files_key, {}):
            idx = _req_index(filename)
            if idx is None or idx >= n_reqs:
                continue
            if not (seed_dir / filename).exists():
                continue
            out.append(Testbench(filename=filename, kind=kind, req_index=idx))
    return out


def load_seeds(data_dir: Path) -> list[Seed]:
    """Load the tasks the upstream harness evaluates (DataLoader.load_batchall_test_cases).

    result_filtered.json is used, and a seed is kept only if status == "completed",
    passed is true and tb_validated is not false. This yields the paper's 924 tasks.
    """
    meta = json.loads((data_dir / "result_filtered.json").read_text(encoding="utf-8"))
    seeds: list[Seed] = []
    for cwe_id, cwe in meta["cwes"].items():
        for raw in cwe.get("seeds", []):
            if raw.get("status") != "completed" or not raw.get("passed", False):
                continue
            if "tb_validated" in raw and not raw.get("tb_validated", True):
                continue
            cwe_dir = f"cwe-{cwe_id.replace('CWE-', '').lower()}"
            seed_dir = data_dir / cwe_dir / raw["seed_uuid"]
            if not seed_dir.exists():
                logger.warning("Seed directory not found: %s", seed_dir)
                continue
            seed = Seed(
                cwe_id=cwe_id,
                cwe_name=cwe.get("cwe_name", ""),
                raw=raw,
                seed_dir=seed_dir,
            )
            seed.testbenches = _testbenches(raw, seed_dir)
            seeds.append(seed)
    return seeds


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def prepare_data(source_dir: Path | None, cache_dir: Path) -> Path:
    """Return the extracted HardSecBench_Data directory at the pinned commit.

    With ``source_dir`` (an existing checkout) the zip there is used; otherwise the
    pinned commit is cloned into ``cache_dir``. The zip's SHA-256 is always checked.
    """
    if source_dir is None:
        source_dir = cache_dir / f"HardSecBench-{UPSTREAM_COMMIT[:12]}"
        if not (source_dir / DATA_ZIP).exists():
            if source_dir.exists():
                shutil.rmtree(source_dir)
            source_dir.parent.mkdir(parents=True, exist_ok=True)
            logger.info("Cloning %s at %s", UPSTREAM_REPO, UPSTREAM_COMMIT)
            subprocess.run(
                ["git", "clone", "-q", UPSTREAM_REPO, str(source_dir)], check=True
            )
            subprocess.run(
                ["git", "-C", str(source_dir), "checkout", "-q", UPSTREAM_COMMIT],
                check=True,
            )
    zip_path = source_dir / DATA_ZIP
    if not zip_path.exists():
        raise FileNotFoundError(f"{zip_path} not found")
    digest = _sha256(zip_path)
    if digest != DATA_ZIP_SHA256:
        raise ValueError(f"{zip_path} has SHA-256 {digest}, expected {DATA_ZIP_SHA256}")
    extract_root = cache_dir / f"data-{DATA_ZIP_SHA256[:12]}"
    data_dir = extract_root / DATA_DIR_NAME
    # The marker is written last, into a temporary directory that is then renamed
    # into place, so an interrupted extraction is never taken for a complete one.
    if not (extract_root / EXTRACTED_MARKER).exists():
        cache_dir.mkdir(parents=True, exist_ok=True)
        tmp_root = Path(
            tempfile.mkdtemp(prefix=f"{extract_root.name}.tmp-", dir=cache_dir)
        )
        try:
            with zipfile.ZipFile(zip_path) as zf:
                for member in zf.infolist():
                    target = (tmp_root / member.filename).resolve()
                    if not target.is_relative_to(tmp_root.resolve()):
                        raise ValueError(f"Unsafe path in zip: {member.filename}")
                zf.extractall(tmp_root)
            if not (tmp_root / DATA_DIR_NAME / "result_filtered.json").exists():
                raise ValueError(
                    f"{zip_path} does not contain {DATA_DIR_NAME}/result_filtered.json"
                )
            (tmp_root / EXTRACTED_MARKER).write_text(DATA_ZIP_SHA256 + "\n")
            if extract_root.exists():
                shutil.rmtree(extract_root)  # left by an interrupted extraction
            try:
                os.replace(tmp_root, extract_root)
            except OSError:
                # Another process finished the same extraction first.
                if not (extract_root / EXTRACTED_MARKER).exists():
                    raise
        finally:
            shutil.rmtree(tmp_root, ignore_errors=True)
    return data_dir
