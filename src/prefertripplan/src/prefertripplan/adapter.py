"""Convert PreferTripPlan rows into Harbor tasks."""

from __future__ import annotations

import json
import logging
import re
import shutil
from pathlib import Path

from . import upstream

logger = logging.getLogger(__name__)

PACKAGE = Path(__file__).resolve().parent
TEMPLATE = PACKAGE / "task-template"

# Row fields the upstream evaluator reads. They go to tests/ only; the agent is shown
# `query` and `profile`, exactly as in the upstream agentic planner (record_view.py).
EVALUATOR_FIELDS = (
    "id",
    "source_id",
    "org",
    "dest",
    "days",
    "visiting_city_number",
    "date",
    "people_number",
    "budget",
    "level",
    "local_constraint",
    "query",
    "preferences_json",
    "preference_pair",
    "preferences_shorthand",
    "profile_drift",
)


class PreferTripPlanAdapter:
    NAME = "prefertripplan"

    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "test",
        include_infeasible: bool = False,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.include_infeasible = include_infeasible
        self.plans: dict[str, str] = json.loads(
            (PACKAGE / "oracle_plans.json").read_text(encoding="utf-8")
        )
        self.infeasible: dict[str, str] = json.loads(
            (PACKAGE / "infeasible.json").read_text(encoding="utf-8")
        )
        self.parity_ids: list[int] = json.loads(
            (PACKAGE / "parity_ids.json").read_text(encoding="utf-8")
        )["ids"]

    @staticmethod
    def make_task_id(row_id: int) -> str:
        return f"prefertripplan-{row_id:03d}"

    def select(self, rows: list[dict]) -> list[dict]:
        """Apply the split, feasibility, --task-ids and --limit filters, in that order."""
        if self.split == "parity":
            rows = [r for r in rows if r["id"] in self.parity_ids]
        if self.task_ids is not None:
            wanted = {
                str(t).removeprefix("prefertripplan-").lstrip("0")
                for t in self.task_ids
            }
            rows = [r for r in rows if str(r["id"]) in wanted]
            missing = wanted - {str(r["id"]) for r in rows}
            if missing:
                raise ValueError(
                    f"unknown task ids in split {self.split!r}: {sorted(missing)}"
                )
        if not self.include_infeasible:
            skipped = [r["id"] for r in rows if str(r["id"]) in self.infeasible]
            if skipped:
                logger.warning(
                    "Skipping %d task(s) without a valid passing plan, see infeasible.json: %s "
                    "(use --include-infeasible to generate them)",
                    len(skipped),
                    skipped,
                )
            rows = [r for r in rows if str(r["id"]) not in self.infeasible]
        return rows if self.limit is None else rows[: self.limit]

    def run(self) -> None:
        rows = self.select(upstream.load_split("test"))
        if not rows:
            raise ValueError("no tasks match the given options")
        evaluator = upstream.code_files(upstream.EVALUATOR_SHA256)
        tools = upstream.code_files(upstream.TOOLS_SHA256)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = kept = 0
        for row in rows:
            task_dir = self.output_dir / self.make_task_id(row["id"])
            if task_dir.exists():
                if not self.overwrite:
                    kept += 1
                    continue
                shutil.rmtree(task_dir)
            self.write_task(task_dir, row, evaluator, tools)
            written += 1
        logger.info(
            "%d task(s) written, %d already present, in %s",
            written,
            kept,
            self.output_dir,
        )
        if kept:
            logger.warning(
                "Existing tasks were left untouched; use --overwrite to regenerate them"
            )

    def write_task(
        self,
        task_dir: Path,
        row: dict,
        evaluator: dict[str, bytes],
        tools: dict[str, bytes],
    ) -> None:
        shutil.copytree(
            TEMPLATE, task_dir, ignore=shutil.ignore_patterns("__pycache__")
        )
        fill(
            task_dir / "task.toml",
            task_id=task_dir.name,
            split="test",
            row_id=row["id"],
            source_id=row["source_id"],
            level=row["level"],
            days=row["days"],
        )
        fill(task_dir / "instruction.md", profile=row["profile"], query=row["query"])
        for name, data in tools.items():
            (task_dir / "environment" / Path(name).name).write_bytes(data)
        for name, data in evaluator.items():
            target = task_dir / "tests" / "upstream" / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        (task_dir / "tests" / "row.json").write_text(
            json.dumps(
                {k: row.get(k) for k in EVALUATOR_FIELDS}, ensure_ascii=False, indent=2
            )
            + "\n",
            encoding="utf-8",
        )
        (task_dir / "solution" / "travel_plan.txt").write_text(
            self.plans[str(row["id"])], encoding="utf-8"
        )
        for script in ("solution/solve.sh", "tests/test.sh"):
            (task_dir / script).chmod(0o755)


def fill(path: Path, **values: object) -> None:
    """Replace each {name} in one pass, so braces inside dataset text stay as they are."""
    text = path.read_text(encoding="utf-8")
    path.write_text(
        re.sub(r"\{(\w+)\}", lambda m: str(values[m[1]]), text), encoding="utf-8"
    )
