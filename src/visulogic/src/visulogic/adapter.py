"""Generate Harbor tasks from VisuLogic (https://arxiv.org/abs/2504.15279).

VisuLogic has 1,000 four-option visual logic questions, each about one image. Every
question becomes one task: the agent looks at the image and writes its answer to
``/app/answer.txt``, and a separate container grades that file.

The data comes from the Hugging Face dataset ``VisuLogic/VisuLogic`` at a pinned
revision and is checked by SHA-256.
"""

import hashlib
import json
import logging
import re
import shutil
import urllib.request
import zipfile
from pathlib import Path

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).resolve().parent / "task-template"
DATASET_REVISION = "3e483f8cca0bc766ecc5f70299f2b8a34b5035ca"
DATASET_URL = (
    f"https://huggingface.co/datasets/VisuLogic/VisuLogic/resolve/{DATASET_REVISION}"
)
SHA256 = {
    "data.jsonl": "969ff4407a433f7282d52635dc4f30bdeacd6ac0e4ea31cf604b85313c8562c0",
    "images.zip": "86157164e4ee61296ed923dca61c115f08ba0633ca7c973029dbec3e0edf555b",
}
CACHE_DIR = Path.home() / ".cache" / "harbor-visulogic" / DATASET_REVISION[:12]

# COT_PROMPT in upstream's models/prompts.py, the prompt behind the paper's Table 1.
COT_PROMPT = (
    "Solve the complex visual logical reasoning problem through step-by-step reasoning. "
    "Think about the reasoning process first and answer the question following this "
    "format: Answer: \\boxed{$LETTER}."
)
TASK_PREFIX = "visulogic__"


def task_name(question_id: str) -> str:
    return f"{TASK_PREFIX}{question_id}"


def fetch(name: str, data_dir: Path | None = None) -> Path:
    """Return a verified copy of a dataset file, downloading it if needed."""
    path = (data_dir or CACHE_DIR) / name
    if data_dir is None and not path.is_file():
        path.parent.mkdir(parents=True, exist_ok=True)
        partial = path.with_name(f"{name}.partial")
        logger.info("Downloading %s/%s", DATASET_URL, name)
        with (
            urllib.request.urlopen(f"{DATASET_URL}/{name}", timeout=120) as response,
            partial.open("wb") as file,
        ):
            shutil.copyfileobj(response, file)
        partial.replace(path)
    with path.open("rb") as file:
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    if digest != SHA256[name]:
        raise ValueError(
            f"{path}: SHA-256 is {digest}, expected {SHA256[name]}. "
            "Delete the file and run again."
        )
    return path


def image_name(content: bytes) -> str:
    """Name an image by its content: 67 of upstream's .png files are JPEGs."""
    return "image.png" if content.startswith(b"\x89PNG") else "image.jpg"


def fill(path: Path, values: dict[str, str]) -> None:
    """Replace each ``{key}`` of ``values`` in a file, in one pass.

    One pass means that a question whose text contains ``{key}`` stays as it is.
    """
    pattern = re.compile("|".join(re.escape(f"{{{key}}}") for key in values))
    text = path.read_text(encoding="utf-8")
    text = pattern.sub(lambda match: values[match.group()[1:-1]], text)
    path.write_text(text, encoding="utf-8", newline="\n")


class VisuLogicAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        data_dir: Path | None = None,
    ):
        """
        Args:
            output_dir: Directory to write the tasks to.
            limit: Generate at most this many tasks.
            overwrite: Replace tasks that already exist, instead of keeping them.
            task_ids: Generate only these tasks, e.g. ``00012`` or ``visulogic__00012``.
            data_dir: Directory with ``data.jsonl`` and ``images.zip``, instead of
                downloading them.
        """
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.data_dir = data_dir

    def run(self) -> None:
        records = self._select_records()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = 0
        with zipfile.ZipFile(fetch("images.zip", self.data_dir)) as images:
            for record in records:
                task_dir = self.output_dir / task_name(record["id"])
                if task_dir.exists():
                    if not self.overwrite:
                        continue
                    shutil.rmtree(task_dir)
                # Renamed when complete, so an interrupted run leaves no partial task
                # that a later run would take for a finished one.
                partial = self.output_dir / f".{task_dir.name}.partial"
                shutil.rmtree(partial, ignore_errors=True)
                self._write_task(partial, record, images.read(record["image_path"]))
                partial.rename(task_dir)
                written += 1
        logger.info(
            "Wrote %d tasks to %s, kept %d that already existed",
            written,
            self.output_dir,
            len(records) - written,
        )

    def _select_records(self) -> list[dict]:
        with fetch("data.jsonl", self.data_dir).open(encoding="utf-8") as file:
            records = {record["id"]: record for record in map(json.loads, file)}
        if self.task_ids:
            wanted = [
                value.rpartition(TASK_PREFIX)[2].zfill(5) for value in self.task_ids
            ]
            unknown = [value for value in wanted if value not in records]
            if unknown:
                raise ValueError(f"Unknown task ids: {', '.join(unknown)}")
            records = {key: records[key] for key in wanted}
        return list(records.values())[: self.limit]

    def _write_task(self, task_dir: Path, record: dict, image: bytes) -> None:
        name = task_name(record["id"])
        shutil.copytree(
            TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__")
        )
        fill(
            task_dir / "task.toml",
            {
                "task_name": name,
                "question_id": record["id"],
                "category": record["tag"],
                "category_slug": record["tag"].lower().replace(" ", "-"),
            },
        )
        # Upstream joins the question and the prompt with one newline.
        fill(
            task_dir / "instruction.md",
            {
                "image_name": image_name(image),
                "prompt": f"{record['question']}\n{COT_PROMPT}",
            },
        )
        fill(task_dir / "solution" / "solve.sh", {"answer": record["label"]})

        # Files that differ between tasks go in a directory named after the task.
        # When Docker sends a build context, it reuses a file from an earlier build if
        # the path, size and modification time are the same. Most task_data.json files
        # have the same size, so at one fixed path a task could get another's answer.
        image_dir = task_dir / "environment" / name
        image_dir.mkdir()
        (image_dir / image_name(image)).write_bytes(image)
        data_dir = task_dir / "tests" / name
        data_dir.mkdir()
        (data_dir / "task_data.json").write_text(
            json.dumps({"id": record["id"], "answer": record["label"]}) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        for script in ("solution/solve.sh", "tests/test.sh"):
            (task_dir / script).chmod(0o755)
