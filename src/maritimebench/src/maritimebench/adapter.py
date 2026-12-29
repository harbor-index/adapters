"""Generate Harbor tasks from MaritimeBench (https://huggingface.co/datasets/Hi-Dolphin/MaritimeBench).

MaritimeBench has 1,888 single-choice questions (3 or 4 options) on shipping:
navigation, marine engineering, electrical engineering, GMDSS and crew training.
Upstream evaluates it with OpenCompass
(``opencompass/configs/datasets/maritimebench/maritimebench_gen.py``): one user
message per question, the option letter parsed from ``<X>`` in the reply, and
accuracy against the reference letter.

Each question becomes one Harbor task. The instruction holds the upstream
prompt, rendered exactly as OpenCompass renders it, and asks for the answer in
``/app/answer.txt``. A separate verifier container parses that file with
upstream's parser and compares the letter.

The data is read from the Hugging Face dataset at a pinned revision and checked
against its SHA-256, so regenerating the tasks always gives the same result.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import random
import shutil
import tempfile
import urllib.request
from pathlib import Path

logger = logging.getLogger(__name__)

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "task-template"

DATASET_REPO = "Hi-Dolphin/MaritimeBench"
DATASET_REVISION = "08839d787bb0a655806b4edb20f3f0e3ee52ebd5"
DATA_FILE = "MaritimeBench.jsonl"
DATA_URL = f"https://huggingface.co/datasets/{DATASET_REPO}/resolve/{DATASET_REVISION}/{DATA_FILE}"
DATA_SHA256 = "9f3ca3cf6f5148985c3553e9bac1b532fe94618430ab8ea312cde48119c45150"
CACHE_DIR = Path.home() / ".cache" / "harbor-maritimebench" / DATASET_REVISION

EXPECTED_SIZE = 1888
TASK_PREFIX = "maritimebench__"
OPTIONS = ("A", "B", "C", "D")

# Parity subset: OpenCompass's own sampler for an integer ``test_range``
# (``load_partial_dataset`` in opencompass/openicl/icl_dataset_reader.py)
# shuffles the indices with ``random.Random(size)`` and keeps the first ``size``.
PARITY_SIZE = 500

# The user message of upstream's prompt template (maritimebench_gen.py at
# open-compass/opencompass@88cc770542f9074c91aa8bc6b8cac91a3fcbd124), verbatim.
UPSTREAM_TEMPLATE = (
    "请回答单选题。要求只输出选项，不输出解释，将选项放在<>里，直接输出答案。示例：\n\n"
    "题目：在船舶主推进动力装置中，传动轴系在运转中承受以下复杂的应力和负荷，但不包括______。\n"
    "选项：\nA. 电磁力\nB. 压拉应力\nC. 弯曲应力\nD. 扭应力\n答：<A> 当前题目:\n"
    " {question}\nA:{A}\nB:{B}\nC:{C}\nD:{D}"
)

PROMPT_START = "<prompt>\n"
PROMPT_END = "\n</prompt>"


def task_id_for(index: int) -> str:
    return f"{TASK_PREFIX}{index:04d}"


def normalize_task_id(value: str) -> str:
    """Accept ``7``, ``0007`` or ``maritimebench__0007``."""
    value = value.strip()
    value = value.removeprefix(TASK_PREFIX)
    if not value.isdigit():
        raise ValueError(f"invalid task id: {value!r}")
    return task_id_for(int(value))


def parity_indices(size: int = PARITY_SIZE, total: int = EXPECTED_SIZE) -> list[int]:
    """The question indices OpenCompass selects with ``test_range=size``."""
    index_list = list(range(total))
    random.Random(x=size).shuffle(index_list)
    return sorted(index_list[:size])


def render_prompt(row: dict) -> str:
    """The user message OpenCompass sends for ``row``.

    OpenCompass fills each ``{field}`` with ``str(value)``. The 496 three-option
    questions have no ``D`` field, which OpenCompass loads as ``None``, so their
    prompt ends with ``D:None``, as upstream's does.
    """
    prompt = UPSTREAM_TEMPLATE
    for key in ("question", "A", "B", "C", "D"):
        prompt = prompt.replace("{" + key + "}", str(row.get(key)))
    return prompt


def render_instruction(prompt: str) -> str:
    template = (TEMPLATE_DIR / "instruction.md").read_text(encoding="utf-8")
    return template.replace("{{PROMPT}}", prompt)


def parse_instruction(instruction: str) -> str:
    """Recover the upstream prompt from a generated ``instruction.md``."""
    try:
        start = instruction.index(PROMPT_START) + len(PROMPT_START)
        end = instruction.rindex(PROMPT_END)
    except ValueError as exc:
        raise ValueError("instruction has no <prompt> block") from exc
    return instruction[start:end]


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def ensure_data(data_file: Path | None = None) -> Path:
    """Return the path of the pinned ``MaritimeBench.jsonl``, downloading it if needed."""
    path = data_file if data_file is not None else CACHE_DIR / DATA_FILE
    if not path.exists():
        if data_file is not None:
            raise FileNotFoundError(path)
        logger.info("Downloading %s", DATA_URL)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".part")
        with (
            urllib.request.urlopen(DATA_URL, timeout=300) as response,
            tmp.open("wb") as out,
        ):
            shutil.copyfileobj(response, out)
        tmp.replace(path)
    actual = _sha256(path)
    if actual != DATA_SHA256:
        raise ValueError(
            f"{path} has SHA-256 {actual}, expected {DATA_SHA256} (revision {DATASET_REVISION})"
        )
    return path


def load_questions(path: Path) -> list[dict]:
    rows = [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    if len(rows) != EXPECTED_SIZE:
        raise ValueError(f"expected {EXPECTED_SIZE} questions, found {len(rows)}")
    for index, row in enumerate(rows):
        options = [key for key in OPTIONS if key in row]
        if options not in (["A", "B", "C"], ["A", "B", "C", "D"]):
            raise ValueError(f"question {index}: unexpected options {options}")
        if row["answer"] not in options:
            raise ValueError(
                f"question {index}: answer {row['answer']!r} not among {options}"
            )
    return rows


class MaritimeBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        *,
        overwrite: bool = False,
        limit: int | None = None,
        task_ids: list[str] | None = None,
        data_file: Path | None = None,
        split: str = "full",
    ) -> None:
        if split not in ("full", "parity"):
            raise ValueError(f"unknown split {split!r}")
        if limit is not None and limit < 0:
            raise ValueError("--limit must be zero or positive")
        self.output_dir = Path(output_dir)
        self.overwrite = overwrite
        self.limit = limit
        self.task_ids = [normalize_task_id(t) for t in task_ids] if task_ids else None
        self.data_file = data_file
        self.split = split

    def select(self, rows: list[dict]) -> list[tuple[int, dict]]:
        indexed = list(enumerate(rows))
        if self.split == "parity":
            keep = set(parity_indices())
            indexed = [(i, row) for i, row in indexed if i in keep]
        if self.task_ids is not None:
            wanted = set(self.task_ids)
            missing = wanted - {task_id_for(i) for i, _ in indexed}
            if missing:
                raise ValueError(f"unknown task ids: {sorted(missing)}")
            indexed = [(i, row) for i, row in indexed if task_id_for(i) in wanted]
        if self.limit is not None:
            indexed = indexed[: self.limit]
        return indexed

    def run(self) -> None:
        rows = load_questions(ensure_data(self.data_file))
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = skipped = 0
        for index, row in self.select(rows):
            if self.write_task(index, row):
                written += 1
            else:
                skipped += 1
        logger.info(
            "Wrote %d tasks to %s (%d existing tasks skipped)",
            written,
            self.output_dir,
            skipped,
        )

    def write_task(self, index: int, row: dict) -> bool:
        task_id = task_id_for(index)
        task_dir = self.output_dir / task_id
        if task_dir.exists() and not self.overwrite:
            return False

        # Build the task next to its final place and move it in when complete,
        # so an interrupted run never leaves a partial task behind.
        staging = Path(tempfile.mkdtemp(prefix=f".{task_id}.", dir=self.output_dir))
        try:
            build = staging / task_id
            shutil.copytree(
                TEMPLATE_DIR,
                build,
                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
            )
            task_toml = build / "task.toml"
            task_toml.write_text(
                task_toml.read_text(encoding="utf-8").replace("{task_id}", task_id),
                encoding="utf-8",
            )
            (build / "instruction.md").write_text(
                render_instruction(render_prompt(row)), encoding="utf-8"
            )
            solve = build / "solution" / "solve.sh"
            solve.write_text(
                solve.read_text(encoding="utf-8").replace("{{ANSWER}}", row["answer"]),
                encoding="utf-8",
            )
            task_data = {"index": index, "answer": row["answer"]}
            (build / "tests" / "task_data.json").write_text(
                json.dumps(task_data, indent=2) + "\n", encoding="utf-8"
            )
            for script in (solve, build / "tests" / "test.sh"):
                os.chmod(script, 0o755)
            if task_dir.exists():
                shutil.rmtree(task_dir)
            build.rename(task_dir)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return True
