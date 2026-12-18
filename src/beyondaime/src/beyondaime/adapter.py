"""Convert the pinned ByteDance-Seed/BeyondAIME test split to Harbor tasks."""

import hashlib
import shutil
import tempfile
from pathlib import Path
from urllib.request import urlopen

import pyarrow as pa
import pyarrow.parquet as pq

REVISION = "c705198ae1043810b1e1693bd879250b51a7a523"
SOURCE = f"https://huggingface.co/datasets/ByteDance-Seed/BeyondAIME/resolve/{REVISION}/data/test.parquet"
SHA256 = "969750458ae4796e783b6b5ae004cf48587f10683bd5b5ac00220c50561e1df6"
TEMPLATE = Path(__file__).parent / "task-template"


def load_problems(source: Path | None) -> dict[str, tuple[str, int]]:
    if source is None:
        with urlopen(SOURCE, timeout=60) as response:
            data = response.read()
    else:
        data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError(
            f"Expected the BeyondAIME test.parquet from {REVISION} (SHA-256 mismatch)"
        )

    # The release has no IDs. Assign them in the pinned file's order before filtering.
    rows = pq.ParquetFile(pa.BufferReader(data)).read().to_pylist()
    if len(rows) != 100:
        raise ValueError(f"Expected 100 test problems, got {len(rows)}")
    problems = {}
    for index, row in enumerate(rows, start=1):
        problem, answer = row["problem"], row["answer"]
        if not isinstance(problem, str) or not problem.strip():
            raise ValueError(f"Empty problem at row {index}")
        if type(answer) is not int or answer <= 0:
            raise ValueError(f"Expected a positive integer answer at row {index}")
        problems[f"beyondaime-{index:03d}"] = (problem, answer)
    return problems


def render_task(directory: Path, task_id: str, problem: str, answer: int) -> None:
    shutil.copytree(
        TEMPLATE, directory, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    for filename, marker, value in (
        ("task.toml", "{task_id}", task_id),
        ("instruction.md", "{problem}", problem),
        ("solution/solve.sh", "{answer}", str(answer)),
        ("tests/test.sh", "{answer}", str(answer)),
    ):
        path = directory / filename
        path.write_text(
            path.read_text(encoding="utf-8").replace(marker, value), encoding="utf-8"
        )
    for script in ("solution/solve.sh", "tests/test.sh"):
        (directory / script).chmod(0o755)


class BeyondAIMEAdapter:
    def __init__(
        self,
        output_dir: Path,
        *,
        source: Path | None = None,
        task_ids: list[str] | None = None,
        limit: int | None = None,
        overwrite: bool = False,
    ):
        self.output_dir = output_dir
        self.source = source
        self.task_ids = task_ids
        self.limit = limit
        self.overwrite = overwrite

    def run(self) -> tuple[int, int]:
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be positive")
        problems = load_problems(self.source)
        selected = list(problems)
        if self.task_ids is not None:
            unknown = set(self.task_ids) - problems.keys()
            if unknown:
                raise ValueError(f"Unknown task IDs: {', '.join(sorted(unknown))}")
            selected = [name for name in selected if name in self.task_ids]
        selected = selected[: self.limit]

        self.output_dir.mkdir(parents=True, exist_ok=True)
        generated = 0
        for task_id in selected:
            target = self.output_dir / task_id
            if target.is_symlink() or (target.exists() and not target.is_dir()):
                raise ValueError(f"Expected a task directory at {target}")
            if target.exists() and not self.overwrite:
                continue
            if target.exists() and not (target / "task.toml").is_file():
                raise ValueError(f"Refusing to replace a non-task directory: {target}")
            # Finish rendering before replacing the selected task. Never clear the dataset.
            with tempfile.TemporaryDirectory(dir=self.output_dir) as temp:
                staged = Path(temp) / task_id
                render_task(staged, task_id, *problems[task_id])
                if target.exists():
                    target.rename(Path(temp) / "previous")
                staged.rename(target)
            generated += 1
        return generated, len(selected) - generated
