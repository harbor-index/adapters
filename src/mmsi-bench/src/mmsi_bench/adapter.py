"""Write one Harbor task per MMSI-Bench question."""

import hashlib
import re
import secrets
import shutil
from pathlib import Path
from typing import Mapping, Sequence

from .data import Question, image_ext, iter_questions, load_difficulty, question_indices
from .prompt import IMAGE_DIR, render_instruction

ORG = "openrobotlab"
TEMPLATE = Path(__file__).parent / "task-template"
_TASK_ID = re.compile(r"(?:mmsi-bench-)?(\d+)")
_PLACEHOLDER = re.compile(r"\{([a-z_]+)\}")


def task_id(index: int) -> str:
    return f"mmsi-bench-{index}"


def task_index(value: str) -> int:
    """The question index of a task id given as mmsi-bench-<index> or <index>."""
    match = _TASK_ID.fullmatch(value.strip())
    if match is None:
        raise ValueError(f"not an MMSI-Bench task id: {value!r} (use mmsi-bench-<index> or <index>)")
    return int(match.group(1))


def normalize_task_id(value: str) -> str:
    return task_id(task_index(value))


def image_name(position: int, data: bytes) -> str:
    """A file name that names neither the benchmark nor the question.

    The short hash of the image's bytes keeps the names of different images
    apart across tasks: Docker can reuse a cached file from another task's
    build when name, size and modification time match
    (https://github.com/harbor-framework/harbor/issues/3827).
    """
    return f"image-{position}-{hashlib.sha256(data).hexdigest()[:8]}{image_ext(data)}"


def toml_str(value: str) -> str:
    """Quote a string as a TOML basic string."""
    out = []
    for ch in value:
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\t":
            out.append("\\t")
        elif ord(ch) < 0x20 or ord(ch) == 0x7F:
            out.append(f"\\u{ord(ch):04X}")
        else:
            out.append(ch)
    return '"' + "".join(out) + '"'


def _fill(template: Path, values: dict[str, str]) -> str:
    # One pass, so substituted text is never scanned again.
    return _PLACEHOLDER.sub(lambda m: values[m.group(1)], template.read_text(encoding="utf-8"))


def _build(q: Question, root: Path, difficulty: str) -> None:
    tid = task_id(q.index)
    images = root / "environment" / "images"
    images.mkdir(parents=True)
    names = []
    for k, data in enumerate(q.images, 1):
        name = image_name(k, data)
        (images / name).write_bytes(data)
        names.append(name)
    shutil.copyfile(TEMPLATE / "environment" / "Dockerfile", root / "environment" / "Dockerfile")
    instruction = render_instruction([f"{IMAGE_DIR}/{name}" for name in names], q.question)
    (root / "instruction.md").write_text(instruction, encoding="utf-8")
    values = {
        "task_id": tid,
        "difficulty": toml_str(difficulty),
        "category": toml_str(q.category),
        "index": str(q.index),
        "num_images": str(len(names)),
        "gold": q.answer,
    }
    (root / "task.toml").write_text(_fill(TEMPLATE / "task.toml", values), encoding="utf-8")
    (root / "solution").mkdir()
    solve = root / "solution" / "solve.sh"
    solve.write_text(_fill(TEMPLATE / "solution" / "solve.sh", {"gold": q.answer}), encoding="utf-8")
    solve.chmod(0o755)
    shutil.copytree(
        TEMPLATE / "tests", root / "tests", ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )


def write_task(q: Question, out_dir: Path, overwrite: bool, difficulty: str) -> bool:
    """Write one task; return False if it already exists and overwrite is off."""
    out_dir = Path(out_dir)
    target = out_dir / task_id(q.index)
    if target.exists() and not overwrite:
        return False
    tmp = out_dir / f".{task_id(q.index)}.tmp-{secrets.token_hex(4)}"
    try:
        _build(q, tmp, difficulty)
        if target.exists():
            shutil.rmtree(target)
        tmp.rename(target)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return True


def generate(
    tsv: Path,
    out_dir: Path,
    task_ids: Sequence[str] | None = None,
    limit: int | None = None,
    overwrite: bool = False,
    difficulty: Mapping[int, str] | None = None,
) -> list[str]:
    """Write the selected tasks in index order and return the ids written.

    difficulty maps a question index to its label; the default is the packaged labels.
    """
    out_dir = Path(out_dir)
    labels = load_difficulty() if difficulty is None else difficulty
    wanted = None
    if task_ids is not None:
        wanted = {task_index(t) for t in task_ids}
        unknown = sorted(wanted - set(question_indices(tsv)))
        if unknown:
            raise ValueError("unknown task ids: " + ", ".join(task_id(i) for i in unknown))
    out_dir.mkdir(parents=True, exist_ok=True)
    for stale in out_dir.glob(".mmsi-bench-*.tmp-*"):
        shutil.rmtree(stale, ignore_errors=True)
    written, selected = [], 0
    for q in iter_questions(tsv, wanted):
        if limit is not None and selected >= limit:
            break
        selected += 1
        if q.index not in labels:
            raise ValueError(f"question {q.index}: no difficulty label")
        if write_task(q, out_dir, overwrite, labels[q.index]):
            written.append(task_id(q.index))
        if wanted is not None and selected == len(wanted):
            break
    return written


class MMSIBenchAdapter:
    """Generate Harbor tasks from a verified copy of the official TSV."""

    def __init__(
        self,
        output_dir: Path,
        tsv: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: Sequence[str] | None = None,
    ):
        self.output_dir = Path(output_dir)
        self.tsv = Path(tsv)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids

    def run(self) -> list[str]:
        return generate(self.tsv, self.output_dir, self.task_ids, self.limit, self.overwrite)
