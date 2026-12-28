"""Generate Harbor tasks from the verified PhySciBench data snapshot."""

import hashlib
import json
import re
import shutil
from pathlib import Path
from tempfile import TemporaryDirectory

TEMPLATE = Path(__file__).with_name("task-template")
EXCLUDED_TYPE = "code-generation"
SUPPORTED_TYPES = {
    "multimodal-qa",
    "long-context-qa",
    "structured-information-extraction",
    "scientific-reasoning",
    "experimental-design",
}


SCOPE = json.loads(Path(__file__).with_name("scope.json").read_text(encoding="utf-8"))
EXCLUDED_IDS = set(SCOPE["historical_oracle_exclusions"]) | set(SCOPE["instruction_exclusions"])

# A pinned allowlist also keeps original-side runner code out of generated tasks.
SCORER_LOCK = Path(__file__).with_name("scorer-sha256.json")


def check_sha256(path: Path, expected: str) -> None:
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected:
        raise ValueError(f"SHA-256 mismatch for {path}: expected {expected}, got {actual}")


class PhySciBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        data_dir: Path,
        *,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "release",
    ) -> None:
        self.output_dir = output_dir
        self.data_dir = data_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split

    def run(self) -> None:
        benchmark = self.data_dir / "physcibench.json"
        if not benchmark.is_file():
            raise FileNotFoundError(f"Missing {benchmark}. Run uv run python scripts/download_data.py.")
        check_sha256(benchmark, SCOPE["data_sha256"]["physcibench.json"])
        records = json.loads(benchmark.read_text(encoding="utf-8"))
        if not isinstance(records, list):
            raise ValueError("physcibench.json must contain a list of records")
        eligible = {}
        known_ids = set()
        for record in records:
            task_id = record["id"]
            if not re.fullmatch(r"physci-[0-9]+", task_id) or task_id in known_ids:
                raise ValueError(f"Invalid or duplicate task ID: {task_id!r}")
            known_ids.add(task_id)
            task_type = record["type"]
            if task_type == EXCLUDED_TYPE:
                continue
            if task_type not in SUPPORTED_TYPES:
                raise ValueError(f"{task_id}: unsupported task type {task_type!r}")
            eligible[task_id] = record

        if self.split != "audit":
            eligible = {task_id: record for task_id, record in eligible.items() if task_id not in EXCLUDED_IDS}
        requested = self.task_ids or []
        if self.split == "parity":
            if requested or self.limit is not None:
                raise ValueError("The parity split requires its complete fixed task list")
            requested = SCOPE["parity_task_ids"]
        unsupported = set(requested) - eligible.keys()
        if unsupported:
            raise ValueError(f"Unknown or excluded task IDs: {', '.join(sorted(unsupported))}")
        selected = [record for task_id, record in eligible.items() if not requested or task_id in requested]
        selected = selected[:self.limit]

        scorer_files = json.loads(SCORER_LOCK.read_text(encoding="utf-8"))
        for name, digest in scorer_files.items():
            check_sha256(TEMPLATE / "tests" / name, digest)
        attachments = {pair for record in selected for pair in self._attachments(record)}
        for source, relative in sorted(attachments):
            check_sha256(source, SCOPE["data_sha256"][f"files/{relative.as_posix()}"])

        if self.output_dir.is_dir() and not self.task_ids and self.limit is None:
            selected_ids = {record["id"] for record in selected}
            stale = sorted(
                path.name for path in self.output_dir.glob("physci-*")
                if path.name not in selected_ids
            )
            if stale:
                raise ValueError(f"Output contains tasks outside the requested split: {', '.join(stale)}. Use a new directory.")

        self.output_dir.mkdir(parents=True, exist_ok=True)
        generated = 0
        skipped = 0
        for record in selected:
            target = self.output_dir / record["id"]
            if target.is_symlink() or (target.exists() and not target.is_dir()):
                raise ValueError(f"Expected a task directory at {target}")
            if target.exists() and not self.overwrite:
                skipped += 1
                continue
            with TemporaryDirectory(dir=self.output_dir, prefix=".physcibench-") as temp:
                staged = Path(temp) / "task"
                self._write_task(staged, record)
                if target.exists():
                    target.rename(Path(temp) / "old")
                    try:
                        staged.rename(target)
                    except OSError:
                        (Path(temp) / "old").rename(target)
                        raise
                else:
                    staged.rename(target)
            generated += 1
        print(f"Generated {generated} tasks in {self.output_dir} ({skipped} existing tasks skipped).")

    def _attachments(self, record: dict) -> list[tuple[Path, Path]]:
        root = (self.data_dir / "files").resolve()
        attachments = []
        for filename in record.get("files") or []:
            relative = Path(filename)
            source = (root / relative).resolve()
            if relative.is_absolute() or ".." in relative.parts or not source.is_relative_to(root):
                raise ValueError(f"{record['id']}: invalid attachment path {filename!r}")
            if not source.is_file():
                raise FileNotFoundError(f"{record['id']}: missing attachment {source}")
            attachments.append((source, relative))
        return attachments

    def _write_task(self, target: Path, record: dict) -> None:
        shutil.copytree(TEMPLATE, target, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for source, relative in self._attachments(record):
            destination = target / "environment" / "files" / relative
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, destination)

        env = target / "environment"
        (env / "files").mkdir(exist_ok=True)
        (env / "files" / ".gitkeep").touch()

        task = target / "task.toml"
        task.write_text(
            task.read_text(encoding="utf-8")
            .replace("{task_id}", record["id"])
            .replace("{task_type}", record["type"]),
            encoding="utf-8",
        )
        instruction = target / "instruction.md"
        attachments = "\n".join(
            f"- `files/{filename}`" for filename in (record.get("files") or [])
        )
        instruction.write_text(
            instruction.read_text(encoding="utf-8").format(
                question=record["question"],
                attachments=f"\nSupporting files:\n{attachments}\n" if attachments else "",
            ),
            encoding="utf-8",
        )

        tests = target / "tests"
        (tests / "sample.json").write_text(
            json.dumps([record], ensure_ascii=False) + "\n", encoding="utf-8"
        )
        (target / "solution" / "reference.txt").write_text(record["answer"], encoding="utf-8")
