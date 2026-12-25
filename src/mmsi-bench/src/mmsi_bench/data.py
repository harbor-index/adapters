"""Read the official MMSI-Bench evaluation file.

This is the TSV the official VLMEvalKit-based harness evaluates, pinned to one
Hugging Face revision and checked against the MD5 that harness hard-codes.
"""

import ast
import base64
import csv
import hashlib
import json
import os
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Collection, Iterator

TSV_URL = (
    "https://huggingface.co/datasets/RunsenXu/MMSI-Bench/resolve/"
    "ec7c92bfaf7728fcca1d61e3e224e190af309436/MMSI_bench.tsv"
)
TSV_MD5 = "c473f72a345f616fa68a628580b573b6"  # DATASET_MD5 in the official mmsi_bench.py
TSV_NAME = "MMSI_bench.tsv"
# The TSV has no difficulty column. These labels are the difficulty column of the
# dataset's parquet release at the same revision, whose id is the TSV index; the
# file records that parquet's URL and SHA-256.
DIFFICULTY_FILE = Path(__file__).parent / "difficulty.json"
# The questions of the parity experiments, one index per line. parity/make_subset.py
# draws them from each category in proportion to its size, with seed 0.
PARITY_FILE = Path(__file__).parent / "parity_subset.txt"
COLUMNS = ["index", "image", "question", "answer", "category"]
CHUNK = 1 << 20

# The TSV labels categories in Chinese; the English names are the question_type
# values of the same questions in the dataset's parquet release.
CATEGORY_EN = {
    "多步推理": "MSR",
    "位置关系 object-object": "Positional Relationship (Obj.–Obj.)",
    "位置关系 cam-cam": "Positional Relationship (Cam.–Cam.)",
    "位置关系 cam-object": "Positional Relationship (Cam.–Obj.)",
    "位置关系 object-scene": "Positional Relationship (Obj.–Reg.)",
    "位置关系 cam-scene": "Positional Relationship (Cam.–Reg.)",
    "位置关系 scene-scene": "Positional Relationship (Reg.–Reg.)",
    "运动感知 object": "Motion (Obj.)",
    "运动感知 camera": "Motion (Cam.)",
    "几何属性 shape": "Attribute (Appr.)",
    "几何属性 measurement": "Attribute (Meas.)",
}


@dataclass(frozen=True)
class Question:
    index: int
    question: str
    answer: str
    category: str
    images: tuple[bytes, ...]


def md5_file(path: Path) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def ensure_tsv(
    tsv: Path | None, cache_dir: Path, url: str | None = None, md5: str | None = None
) -> Path:
    """Return a verified copy of the TSV: the given file, or a cached download."""
    url = url or TSV_URL
    md5 = md5 or TSV_MD5
    if tsv is not None:
        tsv = Path(tsv)
        found = md5_file(tsv)
        if found != md5:
            raise ValueError(f"{tsv} has MD5 {found}, expected {md5} (the official MMSI_Bench TSV)")
        return tsv
    cache_dir = Path(cache_dir).expanduser()
    target = cache_dir / TSV_NAME
    if target.is_file() and md5_file(target) == md5:
        return target
    cache_dir.mkdir(parents=True, exist_ok=True)
    part = cache_dir / (TSV_NAME + ".part")
    digest = hashlib.md5()
    try:
        with urllib.request.urlopen(url) as response, open(part, "wb") as out:
            for chunk in iter(lambda: response.read(CHUNK), b""):
                digest.update(chunk)
                out.write(chunk)
        if digest.hexdigest() != md5:
            raise ValueError(f"download from {url} has MD5 {digest.hexdigest()}, expected {md5}")
        os.replace(part, target)
    finally:
        part.unlink(missing_ok=True)
    return target


def load_difficulty(path: Path = DIFFICULTY_FILE) -> dict[int, str]:
    """Map each question index to easy, medium or hard."""
    with open(path, encoding="utf-8") as f:
        labels = json.load(f)["difficulty"]
    return {int(index): label for index, label in labels.items()}


def load_parity_ids(path: Path | None = None) -> list[int]:
    """The question indices of the parity subset."""
    return [int(x) for x in (path or PARITY_FILE).read_text(encoding="utf-8").split()]


def image_ext(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    raise ValueError(f"unsupported image format (starts with {data[:8]!r})")


def _rows(tsv: Path) -> Iterator[list[str]]:
    csv.field_size_limit(2**31 - 1)
    with open(tsv, newline="", encoding="utf-8") as f:
        reader = csv.reader(f, delimiter="\t")
        header = next(reader)
        if header != COLUMNS:
            raise ValueError(f"unexpected TSV columns {header}, expected {COLUMNS}")
        for row in reader:
            if len(row) != len(COLUMNS):
                raise ValueError(f"row with {len(row)} fields, expected {len(COLUMNS)}")
            yield row


def question_indices(tsv: Path) -> list[int]:
    """The question indices in file order, without decoding any image."""
    return [int(row[0]) for row in _rows(tsv)]


def iter_questions(tsv: Path, indices: Collection[int] | None = None) -> Iterator[Question]:
    """Yield the questions in file order (the official file lists indices 0 to 999).

    With indices, yield only those questions; other rows' images are not decoded.
    """
    for index, image, question, answer, category in _rows(tsv):
        if indices is not None and int(index) not in indices:
            continue
        if answer not in ("A", "B", "C", "D"):
            raise ValueError(f"question {index}: answer {answer!r} is not one of A, B, C, D")
        if category not in CATEGORY_EN:
            raise ValueError(f"question {index}: unknown category {category!r}")
        encoded = ast.literal_eval(image) if image.startswith("[") else [image]
        images = tuple(base64.b64decode(s, validate=True) for s in encoded)
        if not images:
            raise ValueError(f"question {index}: no images")
        yield Question(int(index), question, answer, CATEGORY_EN[category], images)
