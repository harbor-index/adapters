"""Turn CL-bench Life's conversations into Harbor tasks."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
from collections import defaultdict
from collections.abc import Iterable
from pathlib import Path

from .upstream import Task, load_tasks

PACKAGE = Path(__file__).parent
TEMPLATE = PACKAGE / "task-template"
REPLIES = PACKAGE / "reference_replies.jsonl"
RENDERED = ("task.toml", "instruction.md")
COPIED = (
    "environment/Dockerfile",
    "environment/LICENSE.txt",
    "solution/solve.sh",
    "tests/Dockerfile",
    "tests/test.sh",
    "tests/verify.py",
    "tests/judge_prompt.txt",
)
ORG = "tencent"
PARITY_PER_SUBCATEGORY = 5
PARITY_SEED = 42

# In these tasks a rubric contradicts the conversation, a source or another rubric, so a correct
# reply fails: the judge has to grade strictly and wants every rubric met. They are only written
# with --split upstream. The file has the reason for each.
EXCLUDED_TASKS = json.loads((PACKAGE / "excluded_tasks.json").read_text(encoding="utf-8"))


def task_name(task_id: str) -> str:
    return f"clbench-life-{task_id[:8]}"


def message_name(number: int, role: str) -> str:
    return f"{number:02d}_{role}.md"


def parity_rank(task_id: str) -> str:
    """Return a task's place in a random order that doesn't depend on the other tasks."""
    return hashlib.sha256(f"{PARITY_SEED}:{task_id}".encode()).hexdigest()


def parity_ids(tasks: Iterable[Task]) -> set[str]:
    """Choose the first 5 tasks of every subcategory by parity_rank, without the excluded ones.

    If another task is excluded, only that one is replaced.
    """
    by_subcategory: dict[str, list[str]] = defaultdict(list)
    for task in tasks:
        if task.task_id not in EXCLUDED_TASKS:
            by_subcategory[task.subcategory].append(task.task_id)
    ranked = (sorted(ids, key=parity_rank) for ids in by_subcategory.values())
    return {task_id for ids in ranked for task_id in ids[:PARITY_PER_SUBCATEGORY]}


def load_replies(path: Path = REPLIES) -> dict[str, str]:
    """Return the oracle's replies by task ID.

    Upstream has none. A language model wrote these with the rubrics in view; "accepted" says
    whether it then found every rubric met when asked with upstream's judge prompt.
    """
    lines = path.read_text(encoding="utf-8").split("\n")
    return {row["task_id"]: row["reply"] for row in map(json.loads, filter(None, lines))}


def render(template: str, values: dict[str, str]) -> str:
    """Fill {name} placeholders in one pass, so inserted text is never expanded again."""
    return re.sub(r"\{(\w+)\}", lambda match: values.get(match[1], match[0]), template)


def write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # As given on every system: no "\n" becomes "\r\n" on Windows.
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


class CLBenchLifeAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        upstream_dir: Path | None = None,
        agent_network: str = "allowlist",
    ):
        if limit is not None and limit < 1:
            raise ValueError("--limit must be at least 1")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.upstream_dir = upstream_dir
        self.agent_network = agent_network
        self.others: list[str] = []  # tasks in the output folder that the split doesn't have

    def in_split(self, tasks: list[Task]) -> list[Task]:
        if self.split == "parity":
            keep = parity_ids(tasks)
            return [t for t in tasks if t.task_id in keep]
        if self.split == "full":
            return [t for t in tasks if t.task_id not in EXCLUDED_TASKS]
        return tasks

    def select(self, tasks: list[Task]) -> list[Task]:
        """Apply --task-ids and --limit, in that order."""
        if self.task_ids:
            names = {}
            for task in tasks:
                name = task_name(task.task_id)
                names |= dict.fromkeys((task.task_id, name, f"{ORG}/{name}"), task.task_id)
            unknown = [text for text in self.task_ids if text not in names]
            if unknown:
                raise ValueError(f"not in the {self.split} split: {', '.join(unknown)}")
            wanted = {names[text] for text in self.task_ids}
            tasks = [t for t in tasks if t.task_id in wanted]
        return tasks[: self.limit]

    def run(self) -> list[Path]:
        """Write the selected tasks and return the ones that were written."""
        split = self.in_split(load_tasks(self.upstream_dir))
        tasks = self.select(split)
        replies = load_replies()
        # Tasks are built in a folder that Harbor doesn't take for a task, so an interrupted run
        # leaves no half-made one. If the run is killed, the next one removes the folder.
        partial = self.output_dir / ".partial"
        shutil.rmtree(partial, ignore_errors=True)
        partial.mkdir(parents=True)
        written = []
        try:
            for task in tasks:
                path = self.output_dir / task_name(task.task_id)
                if path.exists() and not self.overwrite:
                    continue
                self.write_task(task, replies[task.task_id], partial / "new")
                move_into_place(partial / "new", path, partial / "old")
                written.append(path)
        finally:
            shutil.rmtree(partial, ignore_errors=True)
        # Harbor runs every task in the folder, so what an older version or another split left there matters.
        names = {task_name(task.task_id) for task in split}
        self.others = sorted(p.parent.name for p in self.output_dir.glob("*/task.toml") if p.parent.name not in names)
        return written

    def write_task(self, task: Task, reply: str, path: Path) -> None:
        names = [message_name(i, role) for i, (role, _) in enumerate(task.messages, 1)]
        values = {
            "task_name": task_name(task.task_id),
            "task_id": task.task_id,
            "category": task.category,
            "subcategory": task.subcategory,
            "subcategory_keyword": re.sub(r"[^a-z0-9]+", "-", task.subcategory.lower()).strip("-"),
            "message_count": str(len(task.messages)),
            "rubric_count": str(len(task.rubrics)),
            "agent_network": self.agent_network,
            "message_list": "\n".join(f"{i}. `/app/messages/{name}`" for i, name in enumerate(names, 1)),
        }
        for name in RENDERED:
            text = (TEMPLATE / name).read_text(encoding="utf-8")
            # JSON escapes are valid inside TOML strings.
            escaped = {k: json.dumps(v, ensure_ascii=False)[1:-1] for k, v in values.items()}
            write_text(path / name, render(text, escaped if name == "task.toml" else values))
        for name in COPIED:
            write_text(path / name, (TEMPLATE / name).read_text(encoding="utf-8"))
        for name, (_, content) in zip(names, task.messages, strict=True):
            write_text(path / "environment" / "messages" / name, content)
        write_text(path / "solution" / "answer.md", reply)
        reference = {
            "task_id": task.task_id,
            "rubrics": task.rubrics,
            "reference_sha256": hashlib.sha256(reply.encode("utf-8")).hexdigest(),
        }
        write_text(path / "tests" / "task.json", json.dumps(reference, indent=2, ensure_ascii=False) + "\n")
