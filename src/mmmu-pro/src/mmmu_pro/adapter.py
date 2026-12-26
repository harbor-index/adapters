"""Generate Harbor tasks from MMMU-Pro (standard 10-option and vision settings)."""

from __future__ import annotations

import ast
import io
import json
import random
import re
import shutil
from collections import defaultdict
from pathlib import Path
from typing import Iterable

from PIL import Image

from .upstream import HF_DATASET, HF_REVISION, PROMPTS, SETTINGS, build_prompt, construct_prompt

TEMPLATE_DIR = Path(__file__).parent / "task-template"
PARITY_RATE = 0.1
PARITY_SEED = 42


def sanitize(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def task_name(setting: str, upstream_id: str) -> str:
    return f"{setting}-{sanitize(upstream_id)}"


def image_ext(data: bytes) -> str:
    fmt = (Image.open(io.BytesIO(data)).format or "png").lower()
    return {"jpeg": "jpg", "mpo": "jpg"}.get(fmt, fmt)


def parity_ids(rows: Iterable[dict]) -> set[str]:
    """10% of the standard-setting ids per subject, seed 42. Used for both settings."""
    by_subject: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        by_subject[row["subject"]].append(row["id"])
    rng = random.Random(PARITY_SEED)
    chosen: set[str] = set()
    for subject in sorted(by_subject):
        ids = sorted(by_subject[subject])
        chosen.update(rng.sample(ids, max(1, round(len(ids) * PARITY_RATE))))
    return chosen


def question_block(record: dict, image_files: dict[int, str]) -> str:
    if record["setting"] == "vision":
        return (
            f"The image `/app/task/images/{image_files[1]}` shows a multiple-choice question "
            "and its options. Open the file to see it.\n\n" + PROMPTS["cot"]["vision"]
        )
    refs = "\n".join(f"- `<image {n}>`: `/app/task/images/{name}`" for n, name in sorted(image_files.items()))
    return (
        "The question below refers to images. Open the files to see them:\n"
        f"{refs}\n\n" + construct_prompt(record["question"], record["options"], "cot")
    )


class MMMUProAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        settings: list[str] | None = None,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = set(task_ids) if task_ids else None
        self.split = split
        self.settings = settings or list(SETTINGS)

    def _load(self, setting: str):
        from datasets import Image as HFImage
        from datasets import load_dataset

        ds = load_dataset(HF_DATASET, SETTINGS[setting], split="test", revision=HF_REVISION)
        for col in ds.column_names:
            if col == "image" or col.startswith("image_"):
                ds = ds.cast_column(col, HFImage(decode=False))
        return ds

    def _wanted(self, setting: str, upstream_id: str, keep: set[str] | None) -> bool:
        if keep is not None and upstream_id not in keep:
            return False
        if self.task_ids is None:
            return True
        return upstream_id in self.task_ids or task_name(setting, upstream_id) in self.task_ids

    def run(self) -> list[Path]:
        # A killed run cannot clean up its staging dir.
        for stale in self.output_dir.glob(".*.partial"):
            shutil.rmtree(stale)
        standard = self._load("standard")
        difficulty = {row["id"]: row["topic_difficulty"] for row in standard.select_columns(["id", "topic_difficulty"])}
        keep = parity_ids(standard.select_columns(["id", "subject"])) if self.split == "parity" else None

        written: list[Path] = []
        seen: set[str] = set()
        for setting in self.settings:
            ds = standard if setting == "standard" else self._load(setting)
            for row in ds:
                if self.limit is not None and len(written) >= self.limit:
                    return written
                if not self._wanted(setting, row["id"], keep):
                    continue
                name = task_name(setting, row["id"])
                if name in seen:
                    raise ValueError(f"duplicate task name {name}")
                seen.add(name)
                path = self._write_task(setting, row, name, difficulty.get(row["id"]))
                if path is not None:
                    written.append(path)
        return written

    def _write_task(self, setting: str, row: dict, name: str, difficulty: str | None) -> Path | None:
        final_dir = self.output_dir / name
        if final_dir.exists() and not self.overwrite:
            return None
        # Build in a staging dir so a failed write never leaves a half-made task behind.
        task_dir = self.output_dir / f".{name}.partial"
        shutil.rmtree(task_dir, ignore_errors=True)
        try:
            self._fill_task(task_dir, setting, row, name, difficulty)
        except BaseException:
            shutil.rmtree(task_dir, ignore_errors=True)
            raise
        if final_dir.exists():
            shutil.rmtree(final_dir)
        task_dir.rename(final_dir)
        return final_dir

    def _fill_task(self, task_dir: Path, setting: str, row: dict, name: str, difficulty: str | None) -> None:
        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

        images_dir = task_dir / "environment" / "task" / "images"
        images_dir.mkdir(parents=True)
        image_files: dict[int, str] = {}
        options = ast.literal_eval(str(row["options"]))
        if setting == "vision":
            sources = [(1, row["image"])]
        else:
            # Upstream sends only images named by an <image N> tag in the question or options.
            _, order = build_prompt({"setting": setting, "question": row["question"], "options": options}, "cot")
            sources = [(n, row.get(f"image_{n}")) for n in sorted(set(order))]
        for n, image in sources:
            if image is None:
                raise ValueError(f"{name}: <image {n}> has no image data")
            data = image["bytes"]
            file_name = f"image_{n}.{image_ext(data)}"
            (images_dir / file_name).write_bytes(data)
            image_files[n] = file_name

        record = {"setting": setting, "images": image_files}
        if setting == "standard":
            record["question"] = row["question"]
            record["options"] = options
        (task_dir / "environment" / "task" / "question.json").write_text(json.dumps(record, indent=2, ensure_ascii=False) + "\n")

        (task_dir / "tests" / "config.json").write_text(
            json.dumps({"task_id": name, "upstream_id": row["id"], "setting": setting, "options": options, "answer": row["answer"]}, indent=2, ensure_ascii=False)
            + "\n"
        )

        instruction = (task_dir / "instruction.md").read_text()
        (task_dir / "instruction.md").write_text(instruction.replace("{question_block}", question_block(record, image_files)))

        solve = task_dir / "solution" / "solve.sh"
        solve.write_text(solve.read_text().replace("{answer}", row["answer"]))

        toml = (task_dir / "task.toml").read_text()
        values = {
            "task_name": name,
            "setting": setting,
            "subject_keyword": sanitize(row["subject"]),
            "difficulty": (difficulty or "unknown").lower(),
            "upstream_setting": SETTINGS[setting],
            "upstream_id": row["id"],
            "subject": row["subject"],
            "num_options": str(len(options)),
            "num_images": str(len(image_files)),
        }
        for key, value in values.items():
            toml = toml.replace("{" + key + "}", value)
        (task_dir / "task.toml").write_text(toml)
