"""Convert the official VLMEvalKit TSV, including the original image ordering."""

import base64
import csv
import hashlib
import json
import re
import shutil
import tempfile
from collections import defaultdict
from pathlib import Path
from string import Template

from huggingface_hub import hf_hub_download

REPO = "cyang203912/SSI-Bench"
REVISION = "e9c027c1347999a6182f23a30e0fc65fe1af641c"
TSV_SHA256 = "e0e5948f9993d756906abd6b18997222ada5fd2bcd56d7fc530a028604433120"
ROOT = Path(__file__).parent
ASSETS = json.loads((ROOT / "prompts.json").read_text(encoding="utf-8"))
TASKS = ASSETS["tasks"]


def get_tsv(source_dir: Path | None) -> Path:
    filename = "SSI_Bench.tsv"
    path = (
        source_dir / filename
        if source_dir
        else Path(
            hf_hub_download(REPO, filename, repo_type="dataset", revision=REVISION)
        )
    )
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != TSV_SHA256:
            raise ValueError(f"Unexpected checksum for {filename} at {REVISION}")
    return path


def task_name(source_id: str) -> str:
    if not re.fullmatch(r"(?:ssi-)?[0-9]{1,4}", source_id):
        raise ValueError(f"Invalid task ID: {source_id}")
    return f"ssi-{int(source_id.removeprefix('ssi-')):04d}"


def rows(path: Path):
    previous_limit = csv.field_size_limit(16 * 1024 * 1024)
    try:
        with path.open(encoding="utf-8", newline="") as stream:
            reader = csv.DictReader(stream, delimiter="\t")
            for row in reader:
                if row["task"] not in TASKS or row["question"] not in ASSETS["prompts"]:
                    raise ValueError(f"Unknown task or prompt for {row['index']}")
                yield row
    finally:
        csv.field_size_limit(previous_limit)


def select(index: dict[str, str], split: str) -> set[str]:
    if split in ("full", "test"):
        return set(index)
    if split != "parity":
        raise ValueError("Expected split full, test or parity")
    by_task = defaultdict(list)
    for uid, slug in index.items():
        by_task[slug].append(uid)
    # Allocate 10% proportionally by task using largest remainders, then sample
    # by rank. Sorting both ties and digests keeps the selection reproducible.
    counts = {k: len(v) // 10 for k, v in by_task.items()}
    remaining = len(index) // 10 - sum(counts.values())
    for k in sorted(by_task, key=lambda k: (-(len(by_task[k]) % 10), k))[:remaining]:
        counts[k] += 1

    def rank(uid):
        return hashlib.sha256(f"ssi-bench:{uid}".encode()).digest()

    return {uid for k, v in by_task.items() for uid in sorted(v, key=rank)[: counts[k]]}


def write_task(row: dict, dest: Path) -> None:
    uid, slug = row["index"], row["task"]
    category, n = TASKS[slug]
    answer = json.loads(row["answer"])
    if (
        not isinstance(answer, list)
        or not all(type(x) is int for x in answer)
        or sorted(answer) != list(range(1, n + 1))
        or row["category"] != category
    ):
        raise ValueError(f"Invalid reference or category for {uid}")
    images = json.loads(row["image"])
    expected_views = 6 if slug.startswith("multi_view_") else n + 1
    if not isinstance(images, list) or len(images) != expected_views:
        raise ValueError(f"Invalid image count for {uid}")
    color = row["annotation_color"].strip() or "cyan"
    question = ASSETS["prompts"][row["question"].strip()].format(color=color)
    shutil.copytree(
        ROOT / "task-template",
        dest,
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    env = dest / "environment"
    filenames = []
    for i, encoded in enumerate(images, start=1):
        data = base64.b64decode(encoded, validate=True)
        if not data.startswith(b"\xff\xd8\xff") or not data.endswith(b"\xff\xd9"):
            raise ValueError(f"Invalid JPEG for {uid}, view {i}")
        name = f"view{i}.jpg"
        (env / name).write_bytes(data)
        filenames.append(f"{i}. /app/{name}")
    values = {
        "task_name": task_name(uid),
        "source_id": uid,
        "slug": slug,
        "category": category,
        "revision": REVISION,
        "question": question,
        "files": "\n".join(filenames),
        "answer": json.dumps(answer),
    }
    for name in ("task.toml", "instruction.md", "solution/solve.sh"):
        file = dest / name
        file.write_text(
            Template(file.read_text(encoding="utf-8")).substitute(values),
            encoding="utf-8",
            newline="\n",
        )
    (env / "question.txt").write_bytes(question.encode())
    (env / "view_count.txt").write_text(f"{len(images)}\n", encoding="ascii")
    (dest / "tests/expected.txt").write_text(
        json.dumps(answer) + "\n", encoding="ascii"
    )
    shutil.copyfile(ROOT / "LICENSE-SSI-Bench.txt", dest / "LICENSE-SSI-Bench.txt")


class SSIBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        source_dir: Path | None = None,
    ):
        self.output_dir = output_dir
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.source_dir = source_dir

    def _selection(self, path: Path) -> set[str]:
        index = {}
        for row in rows(path):
            uid = task_name(row["index"])
            if uid in index:
                raise ValueError(f"Duplicate source ID: {uid}")
            index[uid] = row["task"]
        if len(index) != 1000 or set(index.values()) != set(TASKS):
            raise ValueError("Expected all 1,000 questions and 10 task types")
        included = select(index, self.split)
        requested = [task_name(v) for v in self.task_ids or []]
        if len(set(requested)) != len(requested):
            raise ValueError("Duplicate task IDs")
        unknown = set(requested) - included
        if unknown:
            raise ValueError(f"Unknown IDs for {self.split}: {sorted(unknown)}")
        return set((requested or sorted(included))[: self.limit])

    def run(self) -> int:
        if self.limit is not None and self.limit < 1:
            raise ValueError("Expected a positive limit")
        path = get_tsv(self.source_dir)
        targets = self._selection(path)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for child in self.output_dir.iterdir():
            if child.name == "dataset.toml" or child.name.startswith("."):
                continue
            config = child / "task.toml"
            if (
                not self.overwrite
                or child.name not in targets
                or child.is_symlink()
                or not config.is_file()
                or config.is_symlink()
                or f'name = "ssi-bench/{child.name}"'
                not in config.read_text(encoding="utf-8")
            ):
                raise FileExistsError(
                    f"Refusing to replace {child}. Use --overwrite only for generated tasks."
                )
        with tempfile.TemporaryDirectory(dir=self.output_dir) as tmp:
            staging = Path(tmp)
            for row in rows(path):
                name = task_name(row["index"])
                if name in targets:
                    write_task(row, staging / name)
            if {p.name for p in staging.iterdir()} != targets:
                raise ValueError("Source changed during conversion")
            for name in sorted(targets):
                dest = self.output_dir / name
                if dest.exists():
                    shutil.rmtree(dest)
                (staging / name).rename(dest)
        return len(targets)
