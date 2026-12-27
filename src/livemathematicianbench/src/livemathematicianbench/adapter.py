"""Convert the frozen v7 hard sets without exposing solution metadata to the agent."""

import hashlib
import json
import random
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen

TEMPLATE = Path(__file__).with_name("task-template")
RELEASE = "9484874c918ce53b23f2195a27edcd78361369f9"
BASE_URL = f"https://huggingface.co/datasets/hendrydong/livemath-v7-2603-2606/resolve/{RELEASE}"
DEFAULT = "202606"
SPLITS = (DEFAULT, "sanity", "parity")
DIGEST = "e660817bcd71fd2c1580f24c3d9f708f35d1ec11431d4defa827a94433cc082e"
SOURCE = f"{BASE_URL}/202606/hard/qaEval_202606_ge5_hard.json"
LABELS = "ABCDE"
TASK_FILES = (
    "task.toml",
    "instruction.md",
    "environment/Dockerfile",
    "solution/solve.sh",
    "tests/Dockerfile",
    "tests/test.sh",
    "tests/grade.py",
)


def load_june(data_dir: Path | None) -> list[dict]:
    if data_dir is None:
        with urlopen(SOURCE, timeout=60) as response:
            raw = response.read(16 * 1024 * 1024)
    else:
        raw = (data_dir / "hard-202606.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != DIGEST:
        raise ValueError("SHA-256 mismatch for June hard set")
    records = json.loads(raw)
    if not isinstance(records, list) or len(records) != 116:
        raise ValueError("Expected 116 records for June")
    return records


@dataclass(frozen=True)
class Question:
    source_id: str
    prompt: str
    gold: str

    @property
    def slug(self) -> str:
        return "lmb-" + self.source_id.replace(".", "-").replace("::", "-")

    @classmethod
    def from_record(cls, record: dict) -> "Question":
        uid = record["id"]
        if not re.fullmatch(r"\d{4}\.\d{5}v\d+::(?:alt\d+|orig)", uid, re.ASCII):
            raise ValueError(f"Invalid source ID: {uid!r}")
        mcq = record["mcq"]
        question = mcq["question"]
        correct = mcq["correct_choice"]["text"]
        choices = [correct, *(option["text"] for option in mcq["choices"])]
        if (
            len(choices) != len(LABELS)
            or not all(isinstance(s, str) and s.strip() for s in [question, *choices])
            or len({s.strip() for s in choices}) != len(LABELS)
        ):
            raise ValueError(f"Invalid multiple-choice item: {uid}")
        # Upstream derives the theorem type from the split filename, not the row.
        random.Random(f"20260227:{uid}:ge5_hard").shuffle(choices)
        options = "\n".join(
            f"{letter}. {text}" for letter, text in zip(LABELS, choices, strict=True)
        )
        prompt = (
            "Answer the following multiple-choice question.\n"
            "Think carefully, then provide your final answer in the format: "
            "\\boxed{X} where X is A, B, C, D, or E.\n\n"
            f"Question:\n{question}\n\nChoices:\n{options}\n\nYour answer:"
        )
        return cls(uid, prompt, LABELS[choices.index(correct)])


def sample(items: list[Question], split: str) -> list[Question]:
    """Choose two per June prompt-length quartile. Reserve five different sanity IDs."""
    ordered = sorted(items, key=lambda q: (len(q.prompt), q.source_id))
    selected = []
    for i in range(4):
        group = ordered[i * len(items) // 4 : (i + 1) * len(items) // 4]
        group.sort(
            key=lambda q: hashlib.sha256(f"lmb-v7:{q.source_id}".encode()).digest()
        )
        selected.extend(
            group[:2] if split == "parity" else group[2 : 4 if i == 0 else 3]
        )
    return selected


def questions(split: str, data_dir: Path | None) -> list[Question]:
    if split not in SPLITS:
        raise ValueError(f"Unknown split {split}")
    items = [Question.from_record(r) for r in load_june(data_dir)]
    if len({q.slug for q in items}) != len(items):
        raise ValueError("Duplicate task ID")
    return sample(items, split) if split in {"sanity", "parity"} else items


class LiveMathematicianBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        *,
        split: str = DEFAULT,
        data_dir: Path | None = None,
        limit: int | None = None,
        task_ids: list[str] | None = None,
        overwrite: bool = False,
    ):
        self.output_dir = output_dir
        self.split = split
        self.data_dir = data_dir
        self.limit = limit
        self.task_ids = task_ids
        self.overwrite = overwrite

    def selected(self) -> list[Question]:
        if self.limit is not None and self.limit <= 0:
            raise ValueError("--limit must be positive")
        items = questions(self.split, self.data_dir)
        if self.task_ids:
            lookup = {
                k: q
                for q in items
                for k in (q.slug, q.source_id, f"livemathematicianbench/{q.slug}")
            }
            unknown = set(self.task_ids) - lookup.keys()
            if unknown:
                raise ValueError(f"Unknown IDs for {self.split}: {sorted(unknown)}")
            items = list(dict.fromkeys(lookup[k] for k in self.task_ids))
        return items[: self.limit]

    def run(self) -> None:
        items = self.selected()
        templates = {
            Path(name): (TEMPLATE / name).read_text(encoding="utf-8")
            for name in TASK_FILES
        }
        if self.output_dir.is_symlink():
            raise ValueError("Refusing a symlink output directory")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._check_destinations(items, templates)
        for q in items:
            self._write(q, templates)
        print(f"Wrote {len(items)} tasks to {self.output_dir}")

    def _check_destinations(
        self, items: list[Question], templates: dict[Path, str]
    ) -> None:
        # Refuse mixed splits and protect unrelated directories.
        extras = {p.name for p in self.output_dir.iterdir() if p.is_dir()} - {
            q.slug for q in items
        }
        if extras:
            raise ValueError(
                f"Use a clean output directory. Unexpected directories: {sorted(extras)[:3]}"
            )
        for q in items:
            dest = self.output_dir / q.slug
            if dest.is_symlink():
                raise ValueError(f"Unsafe path: {dest}")
            if not dest.exists():
                continue
            if not self.overwrite:
                raise FileExistsError(
                    f"{dest} already exists. To regenerate use --overwrite"
                )
            existing = set()
            for p in dest.rglob("*"):
                if p.is_symlink() or (
                    not p.is_dir() and (not p.is_file() or p.stat().st_nlink != 1)
                ):
                    raise ValueError(f"Unsafe path: {p}")
                if p.is_file():
                    existing.add(p.relative_to(dest))
            if (
                existing != templates.keys()
                or tomllib.loads((dest / "task.toml").read_text())["task"]["name"]
                != f"livemathematicianbench/{q.slug}"
            ):
                raise ValueError(f"Unexpected task contents: {dest}")

    def _write(self, q: Question, templates: dict[Path, str]) -> None:
        for rel, body in templates.items():
            if rel.name == "task.toml":
                body = (
                    body.replace("{slug}", q.slug)
                    .replace("{source_id}", q.source_id)
                    .replace("{month}", DEFAULT)
                    .replace("{url}", SOURCE)
                    .replace("{gold}", q.gold)
                )
            elif rel.name == "instruction.md":
                body = body.format(prompt=q.prompt)
            elif rel == Path("solution/solve.sh"):
                body = body.replace("GOLD_LETTER", q.gold)
            path = self.output_dir / q.slug / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")
            if rel.suffix == ".sh":
                path.chmod(0o755)
