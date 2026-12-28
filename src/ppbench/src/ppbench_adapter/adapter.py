"""Generate Harbor tasks for the PPBench golden direct-ask track."""

import hashlib
import json
import random
import shutil
from collections import Counter, defaultdict
from pathlib import Path
from string import Template
from tempfile import TemporaryDirectory

from ppbench import Puzzle, load_dataset
from ppbench.benchmarks import DirectAskStrategy

from .check_task_set import PREFIX, check_task_set, task_directories

TEMPLATE_DIR = Path(__file__).with_name("task-template")


def task_name(record: dict) -> str:
    digest = hashlib.sha1(record["puzzlink_url"].encode("utf-8")).hexdigest()[:8]
    return f"{PREFIX}{record['pid']}-{digest}"


def parity_task_names(records: list[dict]) -> list[str]:
    by_pid = defaultdict(list)
    for record in records:
        by_pid[record["pid"]].append(record)
    rng = random.Random(42)
    return [
        task_name(record)
        for pid in sorted(by_pid)
        for record in rng.sample(
            sorted(by_pid[pid], key=lambda record: record["puzzlink_url"]), 2
        )
    ]


def render(path: Path, **values: str | int) -> None:
    template = Template(path.read_text(encoding="utf-8"))
    path.write_bytes(template.substitute(values).encode("utf-8"))


class PencilPuzzleBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
    ):
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split

    def run(self) -> None:
        records = load_dataset("golden")
        counts = Counter(record["pid"] for record in records)
        assert len(counts) == 20 and set(counts.values()) == {15}, counts
        tasks = {task_name(record): record for record in records}
        assert len(tasks) == len(records), "Golden dataset task names must be unique"

        names = sorted(tasks)
        if self.split == "parity":
            names = parity_task_names(records)
        if self.task_ids is not None:
            by_id = {name.rsplit("/", 1)[-1]: name for name in names}
            by_id.update((name, name) for name in names)
            unknown = sorted(set(self.task_ids) - by_id.keys())
            if unknown:
                raise ValueError(
                    f"Unknown task IDs in the {self.split} split: {', '.join(unknown)}"
                )
            selected = {by_id[task_id] for task_id in self.task_ids}
            names = [name for name in names if name in selected]

        names = names[: self.limit]
        self._prepare_output(names)
        strategy = DirectAskStrategy()
        for name in names:
            directory = self.output_dir / name.rsplit("/", 1)[-1]
            self._generate(directory, name, tasks[name], strategy)
        check_task_set(self.output_dir, names)

    def _prepare_output(self, names: list[str]) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if not self.overwrite:
            if any(self.output_dir.iterdir()):
                raise ValueError(
                    f"{self.output_dir} is not empty. Use --overwrite to replace tasks."
                )
            return

        selected = {self.output_dir / name.rsplit("/", 1)[-1]: name for name in names}
        existing = task_directories(self.output_dir)
        # Validate ownership before deleting anything, including at selected paths.
        for path in existing.keys() | selected.keys():
            if path.is_symlink() or (
                path.exists() and not existing.get(path, "").startswith(PREFIX)
            ):
                raise ValueError(f"Refusing to replace unrelated path {path}")
        for path, name in existing.items():
            if selected.get(path) != name:
                shutil.rmtree(path)

    def _generate(
        self, directory: Path, name: str, record: dict, strategy: DirectAskStrategy
    ) -> None:
        pid = record["pid"]
        url = record["puzzlink_url"]
        puzzle = Puzzle.from_url(url)
        config = strategy.build_agent(puzzle, None, "x")
        # The pinned Pydantic AI Agent stores static system prompts in order.
        (system_prompt,) = config.agent._system_prompts

        with TemporaryDirectory(prefix=".ppbench-", dir=self.output_dir) as staging:
            task_dir = Path(staging) / directory.name
            shutil.copytree(TEMPLATE_DIR, task_dir)
            render(
                task_dir / "task.toml",
                name=name,
                pid=pid,
                width=record["width"],
                height=record["height"],
                number_required_moves=record["number_required_moves"],
                upstream_id=f"{pid}_{url[-8:]}",
            )
            render(
                task_dir / "instruction.md",
                system_prompt=system_prompt,
                user_prompt=config.prompt,
            )
            (task_dir / "tests" / "config.json").write_text(
                json.dumps({"puzzlink_url": url, "pid": pid}, indent=2) + "\n",
                encoding="utf-8",
            )
            render(
                task_dir / "solution" / "solve.sh",
                moves=json.dumps(record["solution"]["moves_full"], ensure_ascii=False),
            )
            if directory.exists():
                shutil.rmtree(directory)
            task_dir.rename(directory)
