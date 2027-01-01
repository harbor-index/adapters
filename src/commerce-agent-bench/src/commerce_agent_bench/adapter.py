"""Adapter class for generating Harbor tasks from Commerce Agent Bench."""

from __future__ import annotations

from pathlib import Path

from .generation import discover_tasks, ensure_upstream_checkout, generate_single_task


class CommerceAgentBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        source_dir: Path | None = None,
        cache_dir: Path | None = None,
        **kwargs,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.source_dir = Path(source_dir) if source_dir is not None else None
        self.cache_dir = Path(cache_dir) if cache_dir is not None else None
        self.template_dir = Path(__file__).resolve().parent / "task-template"

    def run(self) -> None:
        repo_dir = ensure_upstream_checkout(
            source_dir=self.source_dir,
            cache_dir=self.cache_dir,
        )
        tasks = discover_tasks(repo_dir, split=self.split)

        if self.task_ids:
            requested = set(self.task_ids)
            missing = sorted(requested - {t.task_id for t in tasks})
            if missing:
                raise ValueError(
                    f"Requested task IDs not found in split={self.split!r}: {missing}"
                )
            tasks = [t for t in tasks if t.task_id in requested]

        if self.limit is not None:
            tasks = tasks[: max(0, self.limit)]

        self.output_dir.mkdir(parents=True, exist_ok=True)
        generated = 0
        for task in tasks:
            generate_single_task(
                task=task,
                repo_dir=repo_dir,
                template_dir=self.template_dir,
                output_dir=self.output_dir,
                overwrite=self.overwrite,
            )
            generated += 1

        print(
            f"[commerce-agent-bench] generated {generated} Harbor task(s) in {self.output_dir}",
            flush=True,
        )
