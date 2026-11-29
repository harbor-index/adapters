"""Render the pinned public Kaggle cases into self-contained Harbor tasks."""

import json
import shutil
import tempfile
from pathlib import Path

from .protocol import build_prompt

PACKAGE = Path(__file__).parent
VISIBLE = ("cohort", "question", "options", "type", "select_cap")


def task_id(case):
    return f"hbb-{case['category']}-{case['case_id']:04d}"


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")


class HumanBehaviorBenchAdapter:
    def __init__(self, output_dir, *, split="public", limit=None, overwrite=False, task_ids=None,
                 normalize_reference=False):
        self.output_dir = Path(output_dir)
        self.split = split
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.normalize_reference = normalize_reference

    def run(self):
        cases = json.loads((PACKAGE / "cases.json").read_text())
        if self.split == "parity":
            ids = set(json.loads((PACKAGE / "parity_ids.json").read_text()))
            cases = [case for case in cases if case["case_id"] in ids]
        if self.task_ids:
            requested = set(self.task_ids)
            unknown = requested.difference(map(task_id, cases))
            if unknown:
                raise ValueError(f"Unknown IDs in {self.split}: {sorted(unknown)}")
            cases = [case for case in cases if task_id(case) in requested]
        if self.limit is not None and self.limit < 0:
            raise ValueError("--limit must be nonnegative")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for case in cases[:self.limit]:
            dest = self.output_dir / task_id(case)
            if dest.exists() and not self.overwrite:
                continue
            if dest.is_symlink() or (dest.exists() and not (dest / "task.toml").is_file()):
                raise ValueError(f"Expected a task directory at {dest}")
            with tempfile.TemporaryDirectory(dir=self.output_dir) as scratch:
                stage = Path(scratch) / "task"
                self.render(stage, case, self.normalize_reference)
                if dest.exists():
                    dest.rename(Path(scratch) / "previous")
                try:
                    stage.rename(dest)
                except OSError:
                    previous = Path(scratch) / "previous"
                    if previous.exists():
                        previous.rename(dest)
                    raise

    @staticmethod
    def render(dest, case, normalize_reference=False):
        shutil.copytree(PACKAGE / "task-template", dest)
        for name, fields in [
            ("task.toml", {"task_id": task_id(case), "category": case["category"]}),
            ("instruction.md", {"prompt": build_prompt(case)}),
        ]:
            file = dest / name
            file.write_text(file.read_text().format(**fields))
        if normalize_reference:
            shutil.copyfile(PACKAGE / "normalized_test.py", dest / "tests" / "normalized_test.py")
            (dest / "tests" / "test.sh").write_text(
                "#!/bin/sh\nset -eu\nexec python -I /tests/normalized_test.py\n"
            )
        write_json(dest / "environment" / "case.json", {key: case[key] for key in VISIBLE})
        write_json(dest / "tests" / "reference.json", case)
        write_json(dest / "solution" / "prediction.json", {"values": case["ground_truth"]})
        shutil.copyfile(PACKAGE / "protocol.py", dest / "tests" / "protocol.py")
