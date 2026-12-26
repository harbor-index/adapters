"""Generate Harbor tasks from MMStar (1,500 vision-indispensable multiple-choice questions)."""

from __future__ import annotations

import base64
import csv
import io
import json
import random
import re
import shutil
import sys
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from PIL import Image

from .upstream import HF_DATASET, HF_FILE, HF_REVISION, build_prompt

TEMPLATE_DIR = Path(__file__).parent / "task-template"
TASK_PREFIX = "mmstar/mmstar__"
PARITY_RATE = 0.1
PARITY_SEED = 42
LETTERS = ("A", "B", "C", "D")


def sanitize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def task_name(index: str) -> str:
    return f"mmstar-{int(index):04d}"


def parity_indices(rows: Iterable[dict]) -> set[str]:
    """10% of the questions in each of the 18 sub-axes (l2_category), seed 42."""
    by_axis: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        by_axis[row["l2_category"]].append(row["index"])
    rng = random.Random(PARITY_SEED)
    chosen: set[str] = set()
    for axis in sorted(by_axis):
        ids = sorted(by_axis[axis], key=int)
        chosen.update(rng.sample(ids, max(1, round(len(ids) * PARITY_RATE))))
    return chosen


def load_rows(tsv_path: Path | None = None) -> list[dict]:
    """Read MMStar.tsv, the file upstream's evaluation downloads, at a pinned revision."""
    if tsv_path is None:
        from huggingface_hub import hf_hub_download

        tsv_path = Path(hf_hub_download(HF_DATASET, HF_FILE, repo_type="dataset", revision=HF_REVISION))
    csv.field_size_limit(sys.maxsize)
    with open(tsv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f, delimiter="\t"))
    for row in rows:
        if row["answer"] not in LETTERS:
            raise ValueError(f"unexpected answer {row['answer']!r} for index {row['index']}")
    return rows


class MMStarAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        tsv_path: Path | None = None,
    ):
        if limit is not None and limit < 1:
            raise ValueError(f"--limit must be at least 1, got {limit}")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        # Accept full task names (mmstar/mmstar__mmstar-0017) as well as mmstar-0017 and 17.
        self.task_ids = {t.removeprefix(TASK_PREFIX) for t in task_ids} if task_ids else None
        self.split = split
        self.tsv_path = tsv_path

    def _wanted(self, index: str, keep: set[str] | None) -> bool:
        if keep is not None and index not in keep:
            return False
        if self.task_ids is None:
            return True
        return index in self.task_ids or task_name(index) in self.task_ids

    def _check_task_ids(self, rows: list[dict], keep: set[str] | None) -> None:
        if self.task_ids is None:
            return
        known = {key for row in rows if keep is None or row["index"] in keep for key in (row["index"], task_name(row["index"]))}
        unknown = sorted(self.task_ids - known)
        if unknown:
            where = "the parity split" if keep is not None else "MMStar"
            raise ValueError(f"unknown task ids (not in {where}): {', '.join(unknown)}")

    def run(self) -> list[Path]:
        rows = load_rows(self.tsv_path)
        keep = parity_indices(rows) if self.split == "parity" else None
        self._check_task_ids(rows, keep)
        # Select first, then apply --limit, so a rerun always covers the same first N tasks.
        selected = [row for row in rows if self._wanted(row["index"], keep)]
        if self.limit is not None:
            selected = selected[: self.limit]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        # A killed run cannot clean up its staging dirs.
        for stale in self.output_dir.glob(".*.partial"):
            shutil.rmtree(stale)

        written: list[Path] = []
        seen: set[str] = set()
        for row in selected:
            name = task_name(row["index"])
            if name in seen:
                raise ValueError(f"duplicate task name {name}")
            seen.add(name)
            path = self._write_task(row, name)
            if path is not None:
                written.append(path)
        return written

    def _write_task(self, row: dict, name: str) -> Path | None:
        final_dir = self.output_dir / name
        if final_dir.exists() and not self.overwrite:
            return None
        # Build in a staging dir so a failed write never leaves a half-made task behind.
        task_dir = self.output_dir / f".{name}.partial"
        shutil.rmtree(task_dir, ignore_errors=True)
        try:
            self._fill_task(task_dir, row, name)
        except BaseException:
            shutil.rmtree(task_dir, ignore_errors=True)
            raise
        if final_dir.exists():
            shutil.rmtree(final_dir)
        task_dir.rename(final_dir)
        return final_dir

    def _fill_task(self, task_dir: Path, row: dict, name: str) -> None:
        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

        data = base64.b64decode(row["image"])
        fmt = (Image.open(io.BytesIO(data)).format or "").upper()
        if fmt != "JPEG":
            raise ValueError(f"index {row['index']}: expected a JPEG image, got {fmt or 'unknown'}")
        env_task = task_dir / "environment" / "task"
        env_task.mkdir(parents=True)
        (env_task / "image.jpg").write_bytes(data)
        (env_task / "question.json").write_text(
            json.dumps({"question": row["question"], "image": "image.jpg"}, indent=2, ensure_ascii=False) + "\n"
        )

        (task_dir / "tests" / "config.json").write_text(
            json.dumps({"task_id": name, "answer": row["answer"]}, indent=2) + "\n"
        )

        instruction = (task_dir / "instruction.md").read_text()
        (task_dir / "instruction.md").write_text(instruction.replace("{prompt}", build_prompt(row["question"]).rstrip("\n")))

        solve = task_dir / "solution" / "solve.sh"
        solve.write_text(solve.read_text().replace("{answer}", row["answer"]))

        toml = (task_dir / "task.toml").read_text()
        values = {
            "task_name": name,
            "category": row["category"],
            "category_keyword": sanitize(row["category"]),
            "l2_category": row["l2_category"],
            "source_bench": row["bench"],
        }
        for key, value in values.items():
            toml = toml.replace("{" + key + "}", value.replace("\\", "\\\\").replace('"', '\\"'))
        (task_dir / "task.toml").write_text(toml)
