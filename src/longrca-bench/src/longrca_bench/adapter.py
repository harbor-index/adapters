"""Package unmodified LongRCA histories with separately mounted annotations."""

import hashlib
import json
import re
import shutil
import time
from collections import defaultdict
from dataclasses import dataclass
from http.client import IncompleteRead
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

import pyarrow.parquet as pq

REVISION = "98e00bc71110d836457ea8f7def242908fe768c1"
BASE = f"https://huggingface.co/datasets/CLoud5-real/longrca-bench/resolve/{REVISION}"
SHA256 = {
    "full": "908b021b2bf9dd974151cca22b82786dbde12253800cf8f0ae853639de65d706",
    "mini": "221c9fd6f05a6fafe5ac634eb770fc0becb51dedebbb3759202bf96ec5b91ad5",
}
TEMPLATE = Path(__file__).with_name("task-template")


def slug(qid):
    return re.sub("[^a-z0-9]+", "-", qid.lower()).strip("-")


def parity_ids(ids, split="parity"):
    """Reserve the next hash-ranked example per source for a disjoint sanity run."""
    if split not in {"sanity", "parity"}:
        raise ValueError(f"Unknown experiment split {split}")
    take = slice(12) if split == "parity" else slice(12, 13)
    groups = defaultdict(list)
    for qid in ids:
        groups[qid.split("__")[0]].append(qid)
    selected = set()
    for group in groups.values():
        ranked = sorted(group, key=lambda x: hashlib.sha256(x.encode()).digest())
        selected.update(ranked[take])
    return selected


def download_parquet(path, source):
    url = f"{BASE}/{path.name}"
    for attempt in range(3):
        try:
            with urlopen(url, timeout=120) as response, path.open("wb") as f:
                shutil.copyfileobj(response, f)
            with path.open("rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() != SHA256[source]:
                    raise ValueError("Truncated or unexpected Parquet file")
            return
        except (OSError, IncompleteRead, ValueError) as exc:
            if attempt == 2:
                raise RuntimeError(
                    f"Download failed. Pass {url} locally with --parquet."
                ) from exc
            time.sleep(2**attempt)


@dataclass
class LongRCABenchAdapter:
    output_dir: Path
    split: str = "full"
    parquet: Path | None = None
    limit: int | None = None
    task_ids: list[str] | None = None
    overwrite: bool = False

    def run(self):
        source = "mini" if self.split == "mini" else "full"
        with TemporaryDirectory() as tmp:
            path = self.parquet or Path(tmp) / f"longrca-{source}.parquet"
            if self.parquet is None:
                download_parquet(path, source)
            else:
                with path.open("rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() != SHA256[source]:
                        raise ValueError(
                            f"Expected the pinned {source} Parquet file at {REVISION}"
                        )
            self._generate(path)

    def _generate(self, path):
        ids = pq.read_table(path, columns=["question_ID"])["question_ID"].to_pylist()
        if len(set(map(slug, ids))) != len(ids) or not all(map(slug, ids)):
            raise ValueError("Invalid or colliding task names")
        if self.split in {"sanity", "parity"}:
            subset = parity_ids(ids, self.split)
            ids = [qid for qid in ids if qid in subset]
        lookup = {key: qid for qid in ids for key in (qid, slug(qid))}
        if self.task_ids:
            unknown = set(self.task_ids) - lookup.keys()
            if unknown:
                raise ValueError(f"Unknown IDs in {self.split}: {sorted(unknown)}")
            ids = list(dict.fromkeys(lookup[key] for key in self.task_ids))
        chosen = set(ids[: self.limit])
        # Harbor discovers the whole directory. Reject mixed selections before
        # replacing any task, and never clean up unrelated files implicitly.
        existing = {p.parent.name for p in self.output_dir.glob("*/task.toml")}
        if existing - {slug(qid) for qid in chosen}:
            raise ValueError(
                f"{self.output_dir} contains tasks outside this selection. "
                "Use a separate --output-dir for each split, even with --overwrite."
            )
        self.output_dir.mkdir(exist_ok=True, parents=True)
        for batch in pq.ParquetFile(path).iter_batches(batch_size=16):
            for row in batch.to_pylist():
                qid = row["question_ID"]
                if qid in chosen:
                    self._write(row)
                    chosen.remove(qid)
            if not chosen:
                break
        if chosen:
            raise ValueError(f"Missing records: {sorted(chosen)}")

    def _write(self, row):
        qid = row["question_ID"]
        name = slug(qid)
        dest = self.output_dir / name
        if dest.is_symlink():
            raise ValueError(f"Refusing a symlink destination: {dest}")
        if dest.exists():
            if not self.overwrite:
                raise FileExistsError(f"{dest} exists. Use --overwrite to regenerate.")
            if not (dest / "task.toml").is_file():
                raise ValueError(f"Refusing to replace a non-task directory: {dest}")
            shutil.rmtree(dest)
        history = row["history"]
        if [step["step"] for step in history] != list(range(len(history))):
            raise ValueError(f"Inconsistent step numbering for {qid}")
        shutil.copytree(TEMPLATE, dest, ignore=shutil.ignore_patterns("__pycache__"))
        for filename in ("task.toml", "instruction.md"):
            target = dest / filename
            target.write_text(
                target.read_text().replace("@NAME@", name).replace("@ID@", qid)
            )
        with (dest / "environment/history.jsonl").open("w") as f:
            for step in history:
                print(json.dumps(step, ensure_ascii=False), file=f)
        gold = {
            "question_ID": qid,
            "predicted_role": row["mistake_agent"],
            "predicted_step": row["mistake_step"],
        }
        (dest / "solution/reference.json").write_text(json.dumps(gold))
        (dest / "tests/gold.json").write_text(
            json.dumps(dict(gold, length=len(history)))
        )
