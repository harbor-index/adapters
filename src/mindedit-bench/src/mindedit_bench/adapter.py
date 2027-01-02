"""Convert the pinned MindEdit-Bench release without decoding or relabeling it."""

import hashlib
import re
import shutil
import tempfile
from pathlib import Path
from string import Template

import pyarrow.parquet as pq
from huggingface_hub import hf_hub_download

REPO = "ZODAOfficial/MindEdit-Bench"
REVISION = "d7ed49836c5f1d4c80b92ec5ed145ca1721451b9"
TEMPLATE = Path(__file__).with_name("task-template")
# Config, release size, proportional allocation of 100 questions, LFS SHA-256.
CONFIGS = {
    "cross_view_object_relationship": (
        135,
        13,
        "9cf6c0cca77e64147f288e27235ed40da03124b039376a08acd0cd0842e94da2",
    ),
    "camera_motion": (
        180,
        18,
        "0c0d46337ef395bbd5283f39a0563b1b7b9a0b8d1b5d698619d303856ff6af57",
    ),
    "single_view_perspective_transformation": (
        167,
        17,
        "f30c0fdc5001e8b04ed6a1bc2f1f4991dbcc118714474d49482887da64ab44c5",
    ),
    "cross_view_perspective_transformation": (
        175,
        17,
        "ebe3595945e46af0e295731cfd954ac1e2a6d8d8cc46035c6bdea40d57aac197",
    ),
    "single_view_spatial_editing": (
        177,
        18,
        "6ebba1a0ec074bbace3bbbd5461b87463c18f4045e6ba11abe5fe230c5c3d670",
    ),
    "cross_view_visibility": (
        169,
        17,
        "8ea2e607ea0895ce2585972c6e5bfa980a3879654472764c92e4fa00839cfa02",
    ),
}


def task_name(source_id: str) -> str:
    if not re.fullmatch(r"L(?:[1245]|3[ab])_[0-9]{4}", source_id):
        raise ValueError(f"Invalid source ID: {source_id!r}")
    return source_id.lower().replace("_", "-")


def get_file(config: str, source_dir: Path | None) -> Path:
    filename = f"data/{config}.parquet"
    if source_dir is not None:
        path = source_dir / filename
    else:
        path = Path(
            hf_hub_download(REPO, filename, repo_type="dataset", revision=REVISION)
        )
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != CONFIGS[config][2]:
            raise ValueError(f"Checksum mismatch for {filename} at {REVISION}")
    return path


def parity_ids(ids: list[str], size: int) -> set[str]:
    """Sample independently within each category, invariant to row order."""

    def rank(uid: str) -> bytes:
        return hashlib.sha256(f"mindedit-v1:{uid}".encode()).digest()

    return set(sorted(ids, key=rank)[:size])


def write_task(row: dict, dest: Path) -> None:
    uid = row["id"]
    name = task_name(uid)
    choices = row["choices"]
    letters = "ABCDEFGHIJKLMNOPQRSTUVWX"[: len(choices)]
    if not (
        row["question"].strip()
        and 2 <= len(choices) <= 24
        and row["answer"] in list(letters)
        and all(
            c.startswith(f"{letter}. ")
            for letter, c in zip(letters, choices, strict=True)
        )
    ):
        raise ValueError(f"Invalid question, options or reference for {uid}")
    question = row["question"] + "\n\n" + "\n".join(choices)
    shutil.copytree(
        TEMPLATE, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    for filename, values in (
        ("instruction.md", {"question": question}),
        (
            "task.toml",
            {
                "task_name": name,
                "source_id": uid,
                "category": row["task"].replace("_", "-"),
                "revision": REVISION,
            },
        ),
        ("solution/solve.sh", {"answer": row["answer"]}),
    ):
        file = dest / filename
        file.write_text(
            Template(file.read_text(encoding="utf-8")).substitute(values),
            encoding="utf-8",
            newline="\n",
        )
    (dest / "tests/expected.txt").write_text(row["answer"] + "\n", encoding="ascii")
    env = dest / "environment"
    (env / "question.txt").write_text(question, encoding="utf-8", newline="\n")
    for key in ("view1", "view2", "view3"):
        data = row[key]["bytes"]
        if (
            not data
            or not data.startswith(b"\xff\xd8\xff")
            or not data.endswith(b"\xff\xd9")
        ):
            raise ValueError(f"Invalid JPEG for {uid}/{key}")
        (env / f"{key}.jpg").write_bytes(data)


class MindEditBenchAdapter:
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

    def _selection(self) -> dict[Path, list[str]]:
        if self.split not in ("full", "parity") or (
            self.limit is not None and self.limit < 1
        ):
            raise ValueError("Expected split full or parity and a positive limit")
        requested = [uid.lower().replace("_", "-") for uid in self.task_ids or []]
        if len(set(requested)) != len(requested):
            raise ValueError("Duplicate task IDs")
        index = {}
        for config, (count, quota, _) in CONFIGS.items():
            path = get_file(config, self.source_dir)
            ids = pq.read_table(path, columns=["id"])["id"].to_pylist()
            if len(ids) != count or len(set(ids)) != count:
                raise ValueError(f"Unexpected number of distinct IDs for {config}")
            included = parity_ids(ids, quota) if self.split == "parity" else set(ids)
            for uid in sorted(included):
                key = task_name(uid)
                if key in index:
                    raise ValueError(f"Duplicate task name: {key}")
                index[key] = (path, uid)
        unknown = set(requested) - index.keys()
        if unknown:
            raise ValueError(f"Unknown IDs for {self.split}: {sorted(unknown)}")
        selected = {}
        for name in (requested or list(index))[: self.limit]:
            path, uid = index[name]
            selected.setdefault(path, []).append(uid)
        return selected

    def run(self) -> int:
        selected = self._selection()
        targets = {task_name(uid) for ids in selected.values() for uid in ids}
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for child in self.output_dir.iterdir():
            if child.name == "dataset.toml" or child.name.startswith("."):
                continue
            if child.name not in targets or child.is_symlink() or not child.is_dir():
                raise FileExistsError(
                    f"Unexpected output {child}. Choose a fresh output directory."
                )
            config = child / "task.toml"
            if (
                not self.overwrite
                or not config.is_file()
                or f'name = "mindedit-bench/{child.name}"'
                not in config.read_text(encoding="utf-8")
            ):
                raise FileExistsError(
                    f"Refusing to replace {child}. Use --overwrite only for generated tasks."
                )
        # Validate and stage the complete selection before replacing existing tasks.
        with tempfile.TemporaryDirectory(dir=self.output_dir) as tmp:
            staging = Path(tmp)
            for path, ids in selected.items():
                rows = pq.read_table(path, filters=[("id", "in", ids)]).to_pylist()
                if {row["id"] for row in rows} != set(ids):
                    raise ValueError(f"Missing rows in {path.name}")
                for row in rows:
                    write_task(row, staging / task_name(row["id"]))
            for name in sorted(targets):
                dest = self.output_dir / name
                if dest.exists():
                    shutil.rmtree(dest)
                (staging / name).rename(dest)
        return len(targets)
