"""Build the 200 independent examples and mark membership in the Unseen slice."""
import hashlib
import io
import shutil
import struct
import tempfile
import tomllib
import urllib.request
import zlib
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import pyarrow.parquet as pq
from PIL import Image

REVISION = "5cb4c34a36c09962442fc5b76e2e462b75008329"
BASE = f"https://huggingface.co/datasets/BAAI/RefSpatial-Bench/resolve/{REVISION}/data"
SHARDS = {
    "location": "8a8893a5e37db47b0e104d5c7613acdac48a0359d68e798f677ac195a9b0dd97",
    "placement": "fcf6f1f6fa04c738f7c1c788fa9fa7d33a28713226be2f15a40f15ac1572f470",
    "unseen": "4efbcf513874800d7655761c04a1c42d229560de227753dea0c4b625a5f5462f",
}
TEMPLATE = Path(__file__).with_name("task-template")


def read_rows(cache, split):
    path = cache / f"{split}.parquet"
    if path.exists():
        content = path.read_bytes()
    else:
        url = f"{BASE}/{split}-00000-of-00001.parquet"
        with urllib.request.urlopen(url, timeout=180) as response:
            content = response.read()
    if hashlib.sha256(content).hexdigest() != SHARDS[split]:
        raise ValueError(f"Unexpected SHA-256 for {path}. Check the source revision.")
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
    return pq.read_table(io.BytesIO(content)).to_pylist()


def fingerprint(row):
    # File names and row numbers are local to each split.
    return (row["object"], row["prompt"], row["suffix"], row["step"],
            row["image"]["bytes"], row["mask"]["bytes"])


@dataclass
class Example:
    subset: str
    row: dict
    unseen_id: int | None

    @property
    def task_id(self):
        return f"refspatial-bench-{self.subset}-{self.row['id']:03d}"


def examples(cache):
    unseen = {fingerprint(r): r["id"] for r in read_rows(cache, "unseen")}
    items = [Example(s, r, unseen.get(fingerprint(r)))
             for s in ("location", "placement") for r in read_rows(cache, s)]
    matched = [x.unseen_id for x in items if x.unseen_id is not None]
    if (len(items) != 200 or len({x.task_id for x in items}) != 200
            or sorted(matched) != list(range(77))):
        raise ValueError("Inconsistent primary splits or Unseen mapping")
    return sorted(items, key=lambda x: x.task_id)


def parity_ids(items):
    """Stratify by subset, reasoning steps and Unseen membership, without model scores."""
    # Per step, (ordinary count, Unseen count). Each primary split contributes ten.
    quotas = {"location": {1: (3, 0), 2: (4, 0), 3: (1, 2)},
              "placement": {2: (2, 2), 3: (2, 1), 4: (0, 2), 5: (0, 1)}}
    taken = Counter()
    for x in sorted(items, key=lambda i: hashlib.sha256(i.task_id.encode()).digest()):
        key = x.subset, x.row["step"], x.unseen_id is not None
        if taken[key] < quotas[key[0]][key[1]][key[2]]:
            taken[key] += 1
            yield x.task_id
    if sum(taken.values()) != 20:
        raise ValueError("Incomplete stratified sample")


def write_text(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")


def render(item, dest):
    row = item.row
    raw = row["image"]["bytes"]
    with Image.open(io.BytesIO(raw)) as image:
        name = {"JPEG": "scene.jpg", "PNG": "scene.png"}[image.format]
        size = image.size
        image.verify()
    with Image.open(io.BytesIO(row["mask"]["bytes"])) as mask:
        if mask.mode != "L" or mask.size != size or not mask.getbbox():
            raise ValueError(f"Invalid annotation for {item.task_id}")
        pixels = mask.point([0] + [1] * 255).tobytes()
    # Store only the private binary indicator, preserving upstream mask > 0.
    w, h = size
    (dest / "tests/target.bin").write_bytes(struct.pack(">II", w, h) + zlib.compress(pixels))
    (dest / "environment" / name).write_bytes(raw)
    # A reference point is the centre of a labelled pixel. No model access to this file.
    index = pixels.index(b"\x01")
    point = f"[({(index % w + 0.5) / w:.12f}, {(index // w + 0.5) / h:.12f})]\n"
    write_text(dest / "solution/point.txt", point)
    prompt = (TEMPLATE / "instruction.md").read_text(encoding="utf-8")
    write_text(dest / "instruction.md", prompt.format(
        image_name=name, prompt=row["prompt"], suffix=row["suffix"]))
    config = (TEMPLATE / "task.toml").read_text(encoding="utf-8")
    for key, value in dict(task_id=item.task_id, subset=item.subset, source_id=row["id"],
                           step=row["step"], unseen=str(item.unseen_id is not None).lower()).items():
        config = config.replace("{" + key + "}", str(value))
    write_text(dest / "task.toml", config)
    for script in ("tests/grade.py", "tests/test.sh", "tests/Dockerfile",
                   "solution/solve.sh", "environment/Dockerfile"):
        write_text(dest / script, (TEMPLATE / script).read_text(encoding="utf-8"))
        if script.endswith(".sh"):
            (dest / script).chmod(0o755)


class RefspatialBenchAdapter:
    def __init__(self, output_dir, cache_dir, split="full", limit=None, task_ids=None, overwrite=False):
        self.output_dir = Path(output_dir)
        self.cache_dir = Path(cache_dir)
        self.split = split
        self.limit = limit
        self.task_ids = set(task_ids or ())
        self.overwrite = overwrite

    def run(self):
        if self.split not in {"full", "parity", "location", "placement", "unseen"}:
            raise ValueError(f"Unknown split: {self.split}")
        if self.limit is not None and self.limit < 1:
            raise ValueError("limit must be positive")
        items = examples(self.cache_dir)
        if self.split == "parity":
            subset = set(parity_ids(items))
            items = [x for x in items if x.task_id in subset]
        elif self.split == "unseen":
            items = [x for x in items if x.unseen_id is not None]
        elif self.split != "full":
            items = [x for x in items if x.subset == self.split]
        if self.task_ids:
            missing = self.task_ids - {x.task_id for x in items}
            if missing:
                raise ValueError(f"Unknown task IDs in {self.split}: {sorted(missing)}")
            items = [x for x in items if x.task_id in self.task_ids]
        items = items[:self.limit]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for item in items:
            dest = self.output_dir / item.task_id
            if dest.is_symlink() or (dest.exists() and not self.overwrite):
                raise FileExistsError(dest)
            if dest.exists():
                config = dest / "task.toml"
                if (not config.is_file() or config.is_symlink()
                        or tomllib.loads(config.read_text("utf-8")).get("task", {}).get("name")
                        != f"baai/{item.task_id}"):
                    raise ValueError(f"Refusing to overwrite unrelated directory: {dest}")
        for item in items:
            dest = self.output_dir / item.task_id
            with tempfile.TemporaryDirectory(dir=self.output_dir) as tmp:
                stage = Path(tmp) / item.task_id
                shutil.copytree(TEMPLATE, stage, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
                render(item, stage)
                previous = Path(tmp) / "previous"
                if dest.exists():
                    dest.rename(previous)
                try:
                    stage.rename(dest)
                except OSError:
                    if previous.exists() and not dest.exists():
                        previous.rename(dest)
                    raise
        return [x.task_id for x in items]
