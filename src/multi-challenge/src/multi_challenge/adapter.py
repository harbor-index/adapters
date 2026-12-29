"""Convert Multi-Challenge conversations into Harbor tasks."""

from __future__ import annotations

import base64
import json
import logging
import shutil
from pathlib import Path

from .data import load_records, load_replies, parity_ids
from .oracle import choose_oracle_response

TEMPLATE_DIR = Path(__file__).parent / "task-template"
logger = logging.getLogger(__name__)

ORG = "scale"


class MultiChallengeAdapter:
    """One Harbor task per Multi-Challenge conversation."""

    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        data_file: Path | None = None,
        records: list[dict] | None = None,
        replies: dict[str, dict[str, str] | list[dict[str, str]]] | None = None,
        responses_dir: Path | None = None,
        **kwargs: object,
    ):
        if limit is not None and limit < 0:
            raise SystemExit("--limit must be >= 0")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self._config = kwargs
        self.records = records if records is not None else load_records(data_file)
        if replies is not None:
            self.replies = replies
        elif records is not None:
            self.replies = {}
        else:
            self.replies = load_replies(responses_dir)

    @staticmethod
    def task_dir_name(question_id: str) -> str:
        return f"multi-challenge-{question_id.lower()}"

    @staticmethod
    def task_name(question_id: str) -> str:
        return f"{ORG}/{MultiChallengeAdapter.task_dir_name(question_id)}"

    def _selected(self) -> list[dict]:
        records = self.records
        if self.split == "parity":
            chosen = parity_ids(records)
            records = [record for record in records if record["QUESTION_ID"] in chosen]
        elif self.split != "full":
            raise ValueError(f"Unknown split {self.split!r}. Use 'full' or 'parity'.")

        if self.task_ids:
            wanted = {task_id.lower() for task_id in self.task_ids}
            records = [
                record
                for record in records
                if record["QUESTION_ID"].lower() in wanted
                or self.task_dir_name(record["QUESTION_ID"]) in wanted
                or self.task_name(record["QUESTION_ID"]).lower() in wanted
            ]
        if self.limit is not None:
            records = records[: max(0, self.limit)]
        return records

    def run(self) -> None:
        selected = self._selected()
        if self.task_ids and not selected:
            raise SystemExit(f"No tasks matched --task-ids: {self.task_ids}")
        logger.info("Generating %s Multi-Challenge tasks", len(selected))
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for index, record in enumerate(selected, start=1):
            folder = self.task_dir_name(record["QUESTION_ID"])
            destination = self.output_dir / folder
            if destination.exists():
                if not self.overwrite:
                    logger.warning(
                        "Skipping existing task %s (pass --overwrite to replace it)",
                        folder,
                    )
                    continue
                shutil.rmtree(destination)
            if index == 1 or index % 50 == 0:
                logger.info("Progress: %s/%s - %s", index, len(selected), folder)
            self._prepare_task(record, destination)

    def _prepare_task(self, record: dict, output_dir: Path) -> None:
        output_dir.mkdir(parents=True, exist_ok=True)

        env_dir = output_dir / "environment"
        env_dir.mkdir(exist_ok=True)
        shutil.copy2(
            TEMPLATE_DIR / "environment" / "Dockerfile", env_dir / "Dockerfile"
        )

        tests_dir = output_dir / "tests"
        tests_dir.mkdir(exist_ok=True)
        shutil.copy2(TEMPLATE_DIR / "tests" / "test.sh", tests_dir / "test.sh")
        shutil.copy2(TEMPLATE_DIR / "tests" / "judge.py", tests_dir / "judge.py")
        shutil.copy2(TEMPLATE_DIR / "tests" / "Dockerfile", tests_dir / "Dockerfile")
        reply, source = choose_oracle_response(
            record["TARGET_QUESTION"],
            self.replies.get(record["QUESTION_ID"]),
            record["QUESTION_ID"],
        )
        (tests_dir / "ground_truth.json").write_text(
            json.dumps(
                {
                    "question_id": record["QUESTION_ID"],
                    "axis": record["AXIS"],
                    "target_question": record["TARGET_QUESTION"],
                    "pass_criteria": record["PASS_CRITERIA"],
                    "oracle_source": source,
                },
                indent=2,
                ensure_ascii=False,
            )
            + "\n",
            encoding="utf-8",
        )

        instruction = (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8")
        instruction = instruction.replace(
            "{transcript}", _format_transcript(record["CONVERSATION"])
        )
        (output_dir / "instruction.md").write_text(instruction, encoding="utf-8")

        task_toml = (TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8")
        axis_keyword = record["AXIS"].lower().replace("_", "-")
        task_toml = task_toml.replace(
            "{task_name}", self.task_name(record["QUESTION_ID"])
        )
        task_toml = task_toml.replace("{axis_keyword}", axis_keyword)
        (output_dir / "task.toml").write_text(task_toml, encoding="utf-8")

        solution_dir = output_dir / "solution"
        solution_dir.mkdir(exist_ok=True)
        (solution_dir / "solve.sh").write_text(_solve_script(reply), encoding="utf-8")


def _format_transcript(conversation: list[dict]) -> str:
    blocks: list[str] = []
    for turn in conversation:
        role = turn.get("role", "user")
        content = (turn.get("content") or "").strip()
        blocks.append(f"{role}:\n{content}")
    return "\n\n".join(blocks)


def _solve_script(response: str) -> str:
    payload = base64.b64encode(response.encode("utf-8")).decode("ascii")
    return (
        "#!/bin/bash\n"
        "set -euo pipefail\n"
        "mkdir -p /workspace\n"
        "python3 -c 'import base64, pathlib; "
        'pathlib.Path("/workspace/response.txt").write_bytes('
        f'base64.b64decode("{payload}"))\'\n'
    )
