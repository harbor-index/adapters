"""The pinned SpatialViz-Bench release and the original evaluation code the adapter reuses.

The questions and images come from the Hugging Face dataset at a fixed revision. The prompt
formatting, model call and answer scoring come from the original repository's
evaluation/evaluate.py, which the task template carries verbatim as tests/evaluate.py.
"""

import hashlib
import importlib.util
import io
import os
import urllib.request
import zipfile
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

import pyarrow.parquet

UPSTREAM_REPO = "https://github.com/wangst0181/SpatialViz-Bench"
UPSTREAM_COMMIT = "c27f9111a2674f2ea03e2ca1f5833326cf1eec1a"
UPSTREAM_EVALUATE_SHA256 = "ac4403895527aa5d82284a521e99b18d7df668bc1079c50a6b1872abe61f4718"
EVALUATE_PATH = Path(__file__).parent / "task-template" / "tests" / "evaluate.py"

DATASET_REPO = "PLM-Team/Spatial-Visualization-Benchmark"
DATASET_REVISION = "c722d00b2f740eacb1b56f4cbcd3af47bbbe40b8"
DATASET_FILES = {
    "test-00000-of-00001.parquet": "df7adb86ece21b31a0d9bf928bd76715d075283d298ae02361112ede913a01af",
    "images.zip": "feafd2c5d5f2a210aaae56beb7e983d913cec3005333f81191961c5d25ad6ead",
}
CACHE_ENV_VAR = "SPATIALVIZ_BENCH_CACHE"
EXPECTED_QUESTION_COUNT = 1180


@dataclass(frozen=True)
class Question:
    record: dict
    image_png: bytes


def image_path(record: dict) -> str:
    """The image's path inside images.zip, laid out as the original build_image_path expects."""
    return f"{record['Category']}/{record['Task']}/{record['Level']}/{record['Image_id']}.png"


def load_evaluate() -> ModuleType:
    """The original evaluation/evaluate.py, checked against the pinned commit's copy."""
    digest = hashlib.sha256(EVALUATE_PATH.read_bytes()).hexdigest()
    if digest != UPSTREAM_EVALUATE_SHA256:
        raise ValueError(f"{EVALUATE_PATH} is not evaluation/evaluate.py at {UPSTREAM_COMMIT}")
    spec = importlib.util.spec_from_file_location("spatialviz_evaluate", EVALUATE_PATH)
    evaluate = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(evaluate)
    return evaluate


def cache_dir() -> Path:
    override = os.environ.get(CACHE_ENV_VAR)
    if override:
        return Path(override)
    return Path.home() / ".cache" / "harbor-spatialviz-bench" / DATASET_REVISION


def dataset_file(name: str) -> Path:
    """A dataset file at the pinned revision, downloaded once and checked by sha256."""
    path = cache_dir() / name
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        url = f"https://huggingface.co/datasets/{DATASET_REPO}/resolve/{DATASET_REVISION}/{name}"
        partial = path.with_name(path.name + ".partial")
        urllib.request.urlretrieve(url, partial)
        partial.rename(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if digest != DATASET_FILES[name]:
        raise ValueError(f"{path} has sha256 {digest}, expected {DATASET_FILES[name]}")
    return path


def load_questions() -> list[Question]:
    """Every question of the release in file order, with its image."""
    records = pyarrow.parquet.read_table(dataset_file("test-00000-of-00001.parquet")).to_pylist()
    images = zipfile.ZipFile(io.BytesIO(dataset_file("images.zip").read_bytes()))
    questions = [Question(record, images.read(image_path(record))) for record in records]
    if len(questions) != EXPECTED_QUESTION_COUNT:
        raise ValueError(f"Expected {EXPECTED_QUESTION_COUNT} questions, got {len(questions)}")
    return questions
