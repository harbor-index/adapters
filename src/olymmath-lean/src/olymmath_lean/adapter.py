"""Materialize the frozen subset without exposing references to the agent."""

import hashlib
import json
import shutil
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
TEMPLATE = ROOT / "task-template"
REV = "2c6532ea2cf929ac1c421532af5951553eaee727"
URL = f"https://huggingface.co/datasets/RUC-AIBOX/OlymMATH/resolve/{REV}/data/OlymMATH-LEAN.jsonl"
SHA256 = "8b4d18614cef03f401425b8a681aaf400127b25c20f1136eeb85af776a1815f4"


def load_records(source: Path | None) -> dict[str, dict]:
    if source:
        raw = source.read_bytes()
    else:
        with urllib.request.urlopen(URL, timeout=90) as response:
            raw = response.read()
    if hashlib.sha256(raw).hexdigest() != SHA256:
        raise ValueError("OlymMATH-LEAN.jsonl digest mismatch")
    rows = [json.loads(line) for line in raw.splitlines() if line.strip()]
    ids = json.loads((ROOT / "split.json").read_bytes())
    if len(ids) != 76 or ids != sorted(set(ids)):
        raise ValueError("Expected 76 distinct ordered source IDs")
    if [r["unique_id"] for r in rows] != [f"OlymMATH-LEAN-{i}" for i in range(150)]:
        raise ValueError("Upstream IDs changed")
    return {f"lean-{i}": rows[i] for i in ids}


def write(path: Path, text: str):
    path.write_text(text, encoding="utf-8", newline="\n")


def render(task: Path, row: dict):
    for file in TEMPLATE.rglob("*"):
        if not file.is_file() or "__pycache__" in file.parts:
            continue
        dest = task / file.relative_to(TEMPLATE)
        dest.parent.mkdir(parents=True, exist_ok=True)
        content = file.read_text(encoding="utf-8")
        if file.name == "task.toml":
            content = content.replace(
                "olymmath-lean/template", f"olymmath-lean/{task.name}"
            )
            content = content.replace('"template"', json.dumps(row["unique_id"]))
            content = content.replace(
                'subject = "mathematics"', "subject = " + json.dumps(row["subject"])
            )
        elif file.name == "instruction.md":
            content = content.replace("{{statement}}", row["formal_statement"])
        write(dest, content)
        if dest.suffix == ".sh":
            dest.chmod(0o755)
    write(task / "tests/Goal.lean", row["formal_statement"])
    write(task / "solution/reference.lean", row["formal_proof"])


@dataclass
class OlymMathLeanAdapter:
    output_dir: Path
    source: Path | None = None
    task_ids: list[str] | tuple[str, ...] | None = None
    limit: int | None = None
    overwrite: bool = False

    def run(self):
        return generate(
            self.output_dir, self.source, self.task_ids, self.limit, self.overwrite
        )


def generate(output_dir: Path, source=None, task_ids=None, limit=None, overwrite=False):
    rows = load_records(source)
    names = list(rows) if task_ids is None else task_ids
    if len(set(names)) != len(names) or set(names) - rows.keys():
        raise ValueError("Expected distinct IDs from the frozen split (e.g. lean-0)")
    if limit is not None and limit < 1:
        raise ValueError("limit must be positive")
    output_dir.mkdir(parents=True, exist_ok=True)
    made = skipped = 0
    for name in names[:limit]:
        target = output_dir / name
        if target.is_symlink():
            raise ValueError(f"Refusing symlink: {target}")
        if target.exists() and not overwrite:
            skipped += 1
            continue
        with tempfile.TemporaryDirectory(dir=output_dir) as tmp:
            stage = Path(tmp) / name
            render(stage, rows[name])
            if target.exists():
                config = target / "task.toml"
                if (
                    not config.is_file()
                    or f'name = "olymmath-lean/{name}"'
                    not in config.read_text(encoding="utf-8")
                ):
                    raise ValueError(f"Refusing to replace unrelated path: {target}")
                shutil.move(target, Path(tmp) / "previous")
            try:
                stage.rename(target)
            except OSError:
                if (Path(tmp) / "previous").exists():
                    (Path(tmp) / "previous").rename(target)
                raise
        made += 1
    return made, skipped
