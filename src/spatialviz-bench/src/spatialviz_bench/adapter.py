import json
import re
import shutil
from pathlib import Path

from spatialviz_bench import source
from spatialviz_bench.prompt import ANSWER_PATH, original_prompt, render_instruction

TEMPLATE_DIR = Path(__file__).parent / "task-template"
ORACLE_DELIMITER = "END_OF_REFERENCE_REPLY"
DIFFICULTY_BY_LEVEL = {"Level0": "easy", "Level1": "medium", "Level2": "hard"}


def task_id(record: dict) -> str:
    name = f"{record['Task']}-{record['Level']}-{record['Image_id']}".lower()
    return re.sub(r"[^a-z0-9]+", "-", name).strip("-")


def difficulty(record: dict) -> str:
    return DIFFICULTY_BY_LEVEL[record["Level"].split("-")[0]]


class SpatialVizBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.evaluate = source.load_evaluate()
        self.written: list[str] = []

    def _selected(self) -> list[source.Question]:
        questions = source.load_questions()
        ids = [task_id(question.record) for question in questions]
        duplicates = sorted({one_id for one_id in ids if ids.count(one_id) > 1})
        if duplicates:
            raise ValueError(f"Duplicate task ids would overwrite each other: {', '.join(duplicates)}")
        if self.task_ids:
            missing = sorted(set(self.task_ids) - set(ids))
            if missing:
                raise ValueError(f"Unknown task ids: {', '.join(missing)}")
            questions = [question for question in questions if task_id(question.record) in self.task_ids]
        if self.limit is not None:
            questions = questions[: self.limit]
        return questions

    def _write_task(self, question: source.Question) -> None:
        record = question.record
        one_id = task_id(record)
        task_dir = self.output_dir / one_id
        if task_dir.exists():
            if not self.overwrite:
                return
            shutil.rmtree(task_dir)
        self.written.append(one_id)
        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__"))

        _, original_text = original_prompt(self.evaluate, record)
        (task_dir / "instruction.md").write_text(render_instruction(original_text), encoding="utf-8")
        # Each file that differs between tasks sits in a directory named after the task. Docker's build
        # context transfer reuses a file from an earlier build when its path, size and modification time
        # match, and files written in the same few milliseconds share a modification time, so two tasks'
        # question.json at the same path can swap. The shared files are identical across tasks.
        image_dir = task_dir / "environment" / one_id
        image_dir.mkdir()
        (image_dir / "image.png").write_bytes(question.image_png)

        task_toml = (task_dir / "task.toml").read_text(encoding="utf-8")
        for key, value in {
            "task_id": one_id,
            "difficulty": difficulty(record),
            "category": record["Category"],
            "task": record["Task"],
            "level": record["Level"],
            "image_id": record["Image_id"],
            "upstream_commit": source.UPSTREAM_COMMIT,
            "dataset_revision": source.DATASET_REVISION,
            "answer_path": ANSWER_PATH,
        }.items():
            task_toml = task_toml.replace("{" + key + "}", value)
        (task_dir / "task.toml").write_text(task_toml, encoding="utf-8")

        solve = task_dir / "solution" / "solve.sh"
        solve.write_text(
            solve.read_text(encoding="utf-8")
            .replace("{answer_path}", ANSWER_PATH)
            .replace("{delimiter}", ORACLE_DELIMITER)
            .replace("{answer}", record["Answer"]),
            encoding="utf-8",
        )

        tests_dir = task_dir / "tests"
        test_sh = tests_dir / "test.sh"
        test_sh.write_text(test_sh.read_text(encoding="utf-8").replace("{answer_path}", ANSWER_PATH), encoding="utf-8")
        question_dir = tests_dir / one_id
        question_dir.mkdir()
        (question_dir / "question.json").write_text(
            json.dumps(record, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        (tests_dir / "SOURCE").write_text(
            f"evaluate.py: evaluation/evaluate.py of {source.UPSTREAM_REPO} at commit {source.UPSTREAM_COMMIT}, unmodified.\n"
            f"<task-id>/question.json: one row of {source.DATASET_REPO} at revision {source.DATASET_REVISION}.\n",
            encoding="utf-8",
        )

    def run(self) -> list[str]:
        if self.limit is not None and self.limit < 1:
            raise ValueError(f"--limit must be at least 1, got {self.limit}")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        questions = self._selected()
        for question in questions:
            self._write_task(question)
        return [task_id(question.record) for question in questions]
