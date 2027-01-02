"""Read BabyVision's questions and judge prompt from its own repository.

The zip is the file upstream's evaluate_model.py reads, and the judge prompt is
the LLM_JUDGE_PROMPT string in its utils.py. The repository has no license file,
so neither is copied into this adapter. Both are fetched when tasks are generated
and checked against their git blob IDs at one commit.
"""

from __future__ import annotations

import ast
import hashlib
import io
import json
import os
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

COMMIT = "7f92fd4b1dc1c68b7b936a9bc09c68b4a944a55a"
RAW_URL = f"https://raw.githubusercontent.com/UniPat-AI/BabyVision/{COMMIT}"
DATA_ZIP = "data/babyvision_data.zip"
UTILS = "babyvision_eval/utils.py"
BLOBS = {
    DATA_ZIP: "39c6ac59143c5ad96027569d5c30d69d1d10c4a1",
    UTILS: "c7fc5a5350e38d862fe5a6d5d37a3e67ef583475",
}
ANSWER_FORMAT = "\nThink about the question and give your final answer in \\boxed{Answer} format."


@dataclass(frozen=True)
class Question:
    task_id: int
    answer_type: str  # "choice" or "blank"
    type: str
    subtype: str
    prompt: str  # the text upstream sends to the model and to the judge
    answer: str  # the reference upstream gives the judge
    image: bytes
    image_suffix: str
    mislabeled: bool  # the file's extension names another image type


def git_blob_id(data: bytes) -> str:
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def read_upstream(path: str, checkout: Path | None = None) -> bytes:
    """Return a file of the pinned commit from a local checkout, the cache or GitHub."""
    if checkout is not None:
        data = (Path(checkout) / path).read_bytes()
        if git_blob_id(data) != BLOBS[path]:
            raise ValueError(f"{path} in {checkout} is not the version at commit {COMMIT}")
        return data

    cache_root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
    cached = cache_root / "harbor-babyvision" / COMMIT / path
    if cached.is_file():
        data = cached.read_bytes()
        if git_blob_id(data) == BLOBS[path]:
            return data

    with urllib.request.urlopen(f"{RAW_URL}/{path}", timeout=120) as response:
        data = response.read()
    if git_blob_id(data) != BLOBS[path]:
        raise ValueError(f"the download of {path} does not match commit {COMMIT}")
    cached.parent.mkdir(parents=True, exist_ok=True)
    partial = cached.with_name(cached.name + ".partial")
    partial.write_bytes(data)
    partial.replace(cached)
    return data


def image_suffix(data: bytes) -> str:
    """Name the image by its content: 10 upstream files have the wrong extension."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    raise ValueError("the image is not PNG, JPEG or WebP")


def build_question(row: dict, image: bytes) -> Question:
    """Build the prompt and reference answer as evaluate_model.py does."""
    question = row["question"]
    if row["ansType"] == "blank":
        answer = row["blankAns"]
    elif row["ansType"] == "choice":
        index = int(row["choiceAns"])
        if not 0 <= index < len(row["options"]):
            raise ValueError(f"task {row['taskId']}: no option {index}")
        choices = "\n".join(f"({chr(65 + i)}) {option}" for i, option in enumerate(row["options"]))
        question += "\nChoices:\n" + choices
        answer = chr(65 + index)
    else:
        raise ValueError(f"task {row['taskId']}: unknown answer type {row['ansType']!r}")
    if not answer:
        raise ValueError(f"task {row['taskId']}: no reference answer")
    suffix = image_suffix(image)
    return Question(
        task_id=int(row["taskId"]),
        answer_type=row["ansType"],
        type=row["type"],
        subtype=row["subtype"],
        prompt=question + ANSWER_FORMAT,
        answer=answer,
        image=image,
        image_suffix=suffix,
        mislabeled=suffix != PurePosixPath(row["image"]).suffix.lower().replace(".jpeg", ".jpg"),
    )


def load_questions(checkout: Path | None = None) -> list[Question]:
    """Return all questions in upstream's order."""
    with zipfile.ZipFile(io.BytesIO(read_upstream(DATA_ZIP, checkout))) as archive:
        lines = archive.read("babyvision_data/meta_data.jsonl").decode("utf-8").split("\n")
        rows = [json.loads(line) for line in lines if line.strip()]
        questions = [build_question(row, archive.read(f"babyvision_data/{row['image']}")) for row in rows]
    if len({q.task_id for q in questions}) != len(questions):
        raise ValueError("duplicate task IDs in meta_data.jsonl")
    return questions


def load_judge_prompt(checkout: Path | None = None) -> str:
    """Return LLM_JUDGE_PROMPT from utils.py without running the file."""
    for node in ast.parse(read_upstream(UTILS, checkout)).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", None) == "LLM_JUDGE_PROMPT" for t in node.targets):
            return ast.literal_eval(node.value)
    raise ValueError(f"LLM_JUDGE_PROMPT not found in {UTILS}")
