"""Generate ClassEval tasks without putting tests or references in agent images."""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
import urllib.request

REVISION = "eaeac44d0d5dcd8a95feec50726d66fedc73a98f"
BASE_URL = f"https://raw.githubusercontent.com/FudanSELab/ClassEval/{REVISION}"
FILES = {
    "data/ClassEval_data.json": "50a1ac0e4d0c238573c10c0ab11feae00b14a80ae9e4c9cc28148707ecf0b6a2",
    "classeval_evaluation/test_pipeline.py": "2b41a0acd7b9b7a3d36938c533d2de1510eabd0eb411b548a262fa781efcaa0c",
    "classeval_evaluation/path_util.py": "a067eef08ab41dd11d27a6159188329a38c517a5c9d79f5bb98b5bdd3153b5ef",
    "LICENSE": "3898e13baf0cb8f383766a4e0ef8d9e0c9a55aa323dcc1eae9104081dc60ac0c",
    "README.md": "0fea08cb9eb4efed243628789f178166a6eb40efcefe897e0f0bd49352c38d1f",
}
AUTHORS = ["Xueying Du", "Mingwei Liu", "Kaixin Wang", "Hanlin Wang", "Junwei Liu", "Yixuan Chen", "Jiayi Feng", "Chaofeng Sha", "Xin Peng", "Yiling Lou"]
NOTICE = f"""ClassEval data attribution
Source: https://github.com/FudanSELab/ClassEval/tree/{REVISION}
Authors: {', '.join(AUTHORS)}
Data license: CC BY-NC 4.0, https://creativecommons.org/licenses/by-nc/4.0/
Software license: MIT; see tests/upstream/LICENSE.
Task structure and paths were adapted for Harbor. Upstream task text, tests,
and reference implementations are unedited. Data retains its noncommercial
restriction. Registry redistribution is not yet approved.
"""


def checked_bytes(path: Path, expected: str) -> bytes:
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f"Upstream checksum mismatch: {path}")
    return data


def get_upstream(directory: Path | None, cache_dir: Path | None = None) -> Path:
    if directory is not None:
        root = directory.resolve()
        for relative, digest in FILES.items():
            checked_bytes(root / relative, digest)
        return root
    cache = cache_dir or Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "harbor-classeval"
    root = cache.resolve() / REVISION
    for relative, digest in FILES.items():
        target = root / relative
        if target.exists():
            checked_bytes(target, digest)
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(f"{BASE_URL}/{relative}", timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError(f"Downloaded upstream checksum mismatch: {relative}")
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            stream.write(data)
            temporary = Path(stream.name)
        temporary.replace(target)
    return root


class ClassEvalAdapter:
    def __init__(self, output_dir: Path, limit: int | None = None,
                 overwrite: bool = False, task_ids: list[str] | None = None,
                 upstream_dir: Path | None = None, cache_dir: Path | None = None,
                 split: str = "verified"):
        if limit is not None and limit < 1:
            raise ValueError("--limit must be positive")
        self.output_dir = Path(output_dir).resolve()
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.upstream_dir = upstream_dir
        self.cache_dir = cache_dir
        self.split = split
        self.template = Path(__file__).parent / "task-template"

    def run(self) -> list[str]:
        root = get_upstream(self.upstream_dir, self.cache_dir)
        rows = json.loads((root / "data/ClassEval_data.json").read_text())
        if len(rows) != 100 or len({r["task_id"] for r in rows}) != 100:
            raise ValueError("Unexpected upstream ClassEval count or duplicate IDs")
        exclusions = json.loads((Path(__file__).parent / "exclusions.json").read_text())
        if self.split not in {"full", "verified", "parity"}:
            raise ValueError(f"Unknown split: {self.split}")
        if self.split != "full":
            rows = [r for r in rows if r["task_id"] not in exclusions]
        if self.task_ids:
            requested = set(self.task_ids)
            available = {r["task_id"] for r in rows}
            if requested - available:
                raise ValueError(f"Unknown/excluded task IDs for {self.split}: {sorted(requested - available)}")
            rows = [r for r in rows if r["task_id"] in requested]
        rows.sort(key=lambda r: int(r["task_id"].rsplit("_", 1)[1]))
        if self.limit is not None:
            rows = rows[:self.limit]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        names = [re.sub(r"[^a-z0-9]+", "-", row["task_id"].lower()).strip("-") for row in rows]
        if len(set(names)) != len(names):
            raise ValueError("Task IDs collide after normalization")
        destinations = [self.output_dir / name for name in names]
        for destination in destinations:
            if destination.is_symlink():
                raise ValueError(f"Refusing symlink output: {destination}")
            if destination.exists() and not self.overwrite:
                raise FileExistsError(f"Task exists; use --overwrite: {destination}")
        for row, name, destination in zip(rows, names, destinations, strict=True):
            with tempfile.TemporaryDirectory(prefix=".classeval-", dir=self.output_dir) as staging:
                task = Path(staging) / name
                shutil.copytree(self.template, task)
                (task / "environment/solution.py").write_text(row["skeleton"] + "\n")
                (task / "tests/DATA_LICENSE.txt").write_text(NOTICE)
                for dependency in ("requirements.txt", "install_nltk_data.py", "nltk_resources.json"):
                    shutil.copyfile(task / "environment" / dependency, task / "tests" / dependency)
                (task / "solution/solution.py").write_text(row["solution_code"] + "\n")
                if row["task_id"] == "ClassEval_52":
                    # Upstream chat extraction stripped this reference-only
                    # download preamble. The pinned image already bundles all
                    # three resources; keep the raw reference and derive an
                    # offline Oracle input without changing candidate scoring.
                    preamble = (
                        "nltk.download('averaged_perceptron_tagger')\n"
                        "nltk.download('punkt')\n"
                        "nltk.download('wordnet')\n"
                    )
                    if row["solution_code"].count(preamble) != 1:
                        raise ValueError("Unexpected ClassEval_52 reference preamble")
                    offline = row["solution_code"].replace(preamble, "", 1)
                    (task / "solution/offline_oracle.py").write_text(offline + "\n")
                (task / "tests/test_code.txt").write_text(row["test"])
                metadata = {k: row[k] for k in ("task_id", "class_name", "test_classes", "import_statement")}
                (task / "tests/task_data.json").write_text(json.dumps(metadata, indent=2))
                upstream = task / "tests/upstream"
                upstream.mkdir()
                for relative in ("classeval_evaluation/test_pipeline.py", "classeval_evaluation/path_util.py", "LICENSE"):
                    shutil.copyfile(root / relative, upstream / Path(relative).name)
                instruction = (task / "instruction.md").read_text().replace("{{class_name}}", row["class_name"]).replace("{{skeleton}}", row["skeleton"])
                (task / "instruction.md").write_text(instruction)
                config = (task / "task.toml").read_text().replace("{{task_name}}", f"fudanselab/{name}").replace("{{authors}}", ", ".join("{ name = " + json.dumps(a) + " }" for a in AUTHORS))
                (task / "task.toml").write_text(config)
                (task / "NOTICE.md").write_text(NOTICE)
                (task / "provenance.json").write_text(json.dumps({"upstream_revision": REVISION, "upstream_sha256": FILES, "task_id": row["task_id"], "split": self.split}, indent=2))
                if destination.exists():
                    shutil.rmtree(destination)
                task.replace(destination)
        return names
