"""Turn BabyVision's 388 image questions into Harbor tasks."""

from __future__ import annotations

import json
import random
import re
import shutil
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from .upstream import Question, load_judge_prompt, load_questions

TEMPLATE = Path(__file__).parent / "task-template"
RENDERED = ("task.toml", "instruction.md", "environment/Dockerfile", "solution/solve.sh")
COPIED = ("tests/Dockerfile", "tests/test.sh", "tests/verify.py")
ORG = "unipat-ai"
PARITY_RATE = 0.1
PARITY_SEED = 42


def task_name(task_id: int) -> str:
    return f"babyvision-{task_id:04d}"


def parse_task_id(text: str) -> int:
    """Accept 445, babyvision-0445 and unipat-ai/babyvision-0445."""
    match = re.fullmatch(rf"(?:{ORG}/)?(?:babyvision-)?(\d+)", text)
    if not match:
        raise ValueError(f"not a BabyVision task ID: {text!r}")
    return int(match[1])


def parity_ids(questions: Iterable[Question]) -> set[int]:
    """Draw 10% of every subtype, at least one question each, and add the mislabeled images.

    Only for these does upstream's request differ from the Harbor side's (see parity.py).
    """
    by_subtype: dict[str, list[int]] = defaultdict(list)
    chosen: set[int] = set()
    for question in questions:
        by_subtype[question.subtype].append(question.task_id)
        if question.mislabeled:
            chosen.add(question.task_id)
    rng = random.Random(PARITY_SEED)
    for subtype in sorted(by_subtype):
        ids = sorted(by_subtype[subtype])
        chosen.update(rng.sample(ids, max(1, round(len(ids) * PARITY_RATE))))
    return chosen


def render(template: str, values: dict[str, str]) -> str:
    """Fill {name} placeholders in one pass, so inserted text is never expanded again."""
    return re.sub(r"\{(\w+)\}", lambda match: values.get(match[1], match[0]), template)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Shell scripts with Windows line endings do not run in the container.
    path.write_text(text, encoding="utf-8", newline="\n")
    if path.suffix == ".sh":
        path.chmod(0o755)


def move_into_place(new: Path, path: Path, old: Path) -> None:
    """Put a finished task at its path. The task that was there is only deleted after that."""
    if path.exists():
        path.rename(old)
    try:
        new.rename(path)
    except OSError:
        if old.exists():
            old.rename(path)
        raise
    if old.exists():
        shutil.rmtree(old)


class BabyVisionAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        checkout: Path | None = None,
        agent_network: str = "allowlist",
    ):
        if limit is not None and limit < 1:
            raise ValueError("--limit must be at least 1")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.checkout = checkout
        self.agent_network = agent_network

    def select(self, questions: list[Question]) -> list[Question]:
        """Apply --split, --task-ids and --limit, in that order."""
        if self.split == "parity":
            keep = parity_ids(questions)
            questions = [q for q in questions if q.task_id in keep]
        if self.task_ids:
            wanted = {parse_task_id(text) for text in self.task_ids}
            missing = wanted - {q.task_id for q in questions}
            if missing:
                raise ValueError(f"not in the {self.split} split: {', '.join(map(str, sorted(missing)))}")
            questions = [q for q in questions if q.task_id in wanted]
        return questions[: self.limit]

    def run(self) -> list[Path]:
        """Write the selected tasks and return the ones that were written."""
        questions = self.select(load_questions(self.checkout))
        judge_prompt = load_judge_prompt(self.checkout)
        # Tasks are built in a folder that Harbor doesn't take for a task, so an interrupted run
        # leaves no half-made one. If the run is killed, the next one removes the folder.
        partial = self.output_dir / ".partial"
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir(parents=True)
        written = []
        try:
            for question in questions:
                path = self.output_dir / task_name(question.task_id)
                if path.exists() and not self.overwrite:
                    continue
                self.write_task(question, judge_prompt, partial / "new")
                move_into_place(partial / "new", path, partial / "old")
                written.append(path)
        finally:
            shutil.rmtree(partial, ignore_errors=True)
        return written

    def write_task(self, question: Question, judge_prompt: str, path: Path) -> None:
        image_name = f"image{question.image_suffix}"
        values = {
            "task_name": task_name(question.task_id),
            "task_id": str(question.task_id),
            "type": question.type,
            "subtype": question.subtype,
            "subtype_keyword": re.sub(r"[^a-z0-9]+", "-", question.subtype.lower()).strip("-"),
            "answer_type": question.answer_type,
            "image_name": image_name,
            "prompt": question.prompt,
            "answer": question.answer,
            "agent_network": self.agent_network,
        }
        for name in RENDERED:
            text = (TEMPLATE / name).read_text(encoding="utf-8")
            # JSON escapes are valid inside TOML strings.
            escaped = {k: json.dumps(v, ensure_ascii=False)[1:-1] for k, v in values.items()}
            write_text(path / name, render(text, escaped if name == "task.toml" else values))
        for name in COPIED:
            write_text(path / name, (TEMPLATE / name).read_text(encoding="utf-8"))
        (path / "environment" / image_name).write_bytes(question.image)
        reference = {"task_id": question.task_id, "question": question.prompt, "answer": question.answer}
        write_text(path / "tests" / "task.json", json.dumps(reference, indent=2, ensure_ascii=False) + "\n")
        write_text(path / "tests" / "judge_prompt.txt", judge_prompt)
