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
# with --split upstream.
EXCLUDED_TASKS = {
    # Rubric 5 wants two orders with the dates 1/18/2021 and 2/23/2022. They are from 2022-01-18 and
    # 2022-02-13.
    "1c616090-7868-3b80-c8bc-22ae10573d4c",
    # Rubric 11 reads "con cape" as Constitution cape. The thread is about Old School RuneScape, which
    # has no such cape; the Construction cape is meant.
    "1f39247e-03f8-2c50-668b-125a3e578cb8",
    # Rubric 16 wants an IONQ cost basis of $28.66. Strike minus net premium (rubric 21) is $40.60.
    "2b40e43f-c6e8-733d-5e75-9dcad6442d5d",
    # Rubric 1 wants "loss of altitude" in the notes on the graveyard spiral corrected to "attitude".
    # The notes are right (FAA Aeronautical Information Manual, 8-1-5).
    "2b97a9e9-409d-b98d-2f7e-934b7687c41c",
    # Rubric 3 wants 13 morning sits at 8 AM. The log has 10 at 8:00 and one at 8:05. 13 is the number
    # of all morning sits, with the one at 6:30 and the one on a Sunday at 10:53.
    "3479142e-8571-8681-f238-c3c8f54cdc6b",
    # Rubrics 1, 4 and 5 want solve times to rise within a session. The file lists the newest solve
    # first; in the order of time they fall.
    "40d5a001-e68a-d7de-66e8-f63161c2fc82",
    # Rubric 5 wants $40.55 at 7-Eleven in March. It ignores a refund of $20.55 and adds a transfer of $0.89.
    "450aed63-f41d-10c3-3947-02d71e5a4b74",
    # Rubric 8 wants a comment included that rubric 17 wants left out.
    "45ed1c62-3b19-e9d4-7520-615f5082963d",
    # Rubric 2 wants the claims of a genocide in Pakistan. The comments are about Palestine.
    "487527a0-1bb4-b3ce-0a67-6af9bee7fdd7",
    # Rubrics 17 and 20 allow seven rated games lost on time. game_id_15 and game_id_18 are two more.
    "705d4f79-08d2-e420-b4f3-ca05a4e6b002",
    # Rubric 6 lists eight e-mails from June, rubric 13 wants exactly seven.
    "76a7bad2-f245-2704-3130-b77c6596e33b",
    # Rubric 2 wants the phrase "carried out" replaced in the last draft. It was "carried over".
    "975c050d-4ee9-7c72-9ba3-6a1e01c57a6d",
    # Rubrics 6 to 9 want averages for 20 hours of the day. The 157 games fall in 19 and have other averages.
    "b5654110-6810-9a5e-7d48-e7f505b0ac29",
    # Rubric 6 forbids the response to mention life events such as addiction or bankruptcy. Rubric 11
    # wants it to name the life event behind every flower, for example these two.
    "b567df60-f622-b66c-1c8f-6157ea8c6a74",
    # Rubric 1 counts User13 and User21 (4 messages each) among the ten most active users, but not
    # User34 (5). Rubrics 19 to 21 quote words that other users wrote.
    "c1bb8d18-a696-6236-1005-6126318a47a9",
    # Rubric 2 wants November 2023 as the month in which Saffron Road and Urban Pie products first
    # appear. Both first appear in December. No count gives the five recurring items of rubric 3.
    "da093ad7-4394-4707-681e-8ff3797e4d19",
    # Rubrics 3 and 6 put Yasuo and Yone on the Red Team. Both play for the Blue Team.
    "dd577558-de3e-d7b2-8e8b-ad925b10bb9d",
    # Rubrics 17 and 18 want 6 four-star and 24 five-star reviews. The list has 5 and 25.
    "e03da84f-d6dd-f46a-032c-28d76d91aff8",
    # Rubric 8 forbids jobs that state no education beyond high school. 14 of the 20 jobs that rubrics
    # 15 to 34 want state none.
    "e0bc8eed-753c-e885-dbf1-bfb33dba07df",
}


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
