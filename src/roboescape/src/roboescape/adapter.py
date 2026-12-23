"""Build Harbor tasks using pinned level digests and precomputed upstream tool budgets."""

import json
from hashlib import sha256
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).parent
SHELL_GUIDE = "\n" + (ROOT / "shell-guide.md").read_text(encoding="utf8")
REV = "09e972677244e83b437f7c4c903a3b011c831b60"
SOURCE = f"https://huggingface.co/FudanCVL/RoboEscape/resolve/{REV}/"


def selected(split):
    records = json.loads((ROOT / "levels.json").read_text(encoding="utf8"))
    if split == "parity":
        basic = [r for r in records if r["tier"] == "basic"]
        return sorted(basic, key=lambda r: sha256(r["path"].encode()).digest())[:5]
    if split != "full":
        raise ValueError(f"Invalid split {split}")
    return records


class RoboEscapeAdapter:
    def __init__(self, output_dir, data_dir=None):
        self.output_dir = Path(output_dir)
        self.data_dir = Path(data_dir) if data_dir else None

    def level(self, row):
        if self.data_dir:
            raw = (self.data_dir / row["path"]).read_bytes()
        else:
            with urlopen(SOURCE + row["path"], timeout=60) as response:
                raw = response.read()
        if sha256(raw).hexdigest() != row["sha256"]:
            raise ValueError(f"Invalid level checksum for {row['id']}")
        return raw

    def run(self, split="full", task_ids=None, limit=None, overwrite=False):
        records = selected(split)
        if task_ids:
            wanted = {
                s.removeprefix("fudancvl/").removeprefix("roboescape-")
                for s in task_ids
            }
            missing = wanted.difference(r["id"] for r in records)
            if missing:
                raise ValueError(f"Unknown tasks for {split}: {sorted(missing)}")
            records = [r for r in records if r["id"] in wanted]
        if limit is not None and limit < 1:
            raise ValueError("limit must be positive")
        tasks = []
        for r in records[:limit]:
            name = "roboescape-" + r["id"]
            dest = self.output_dir / name
            if dest.exists() and not overwrite:
                raise FileExistsError(f"{dest} exists, use --overwrite to update")
            payload = self.level(r)
            subs = {
                "__NAME__": "fudancvl/" + name,
                "__LEVEL__": r["id"],
                "__TIER__": r["tier"],
                "__BUDGET__": str(r["budget"]),
                "__SHA256__": r["sha256"],
            }
            template = ROOT / "task-template"
            reference = ROOT / "solutions" / (r["id"] + ".sh")
            if not reference.is_file():
                reference = template / "solution" / "controller.sh"
            controller = reference.read_text(encoding="utf8").replace(
                "__LEVEL__", r["id"]
            )
            subs["__CONTROLLER_SHA__"] = sha256(controller.encode()).hexdigest()
            for src in sorted(template.rglob("*")):
                if not src.is_file() or "__pycache__" in src.parts:
                    continue
                out = dest / src.relative_to(template)
                if (
                    not out.resolve().is_relative_to(self.output_dir.resolve())
                    or out.is_symlink()
                ):
                    raise ValueError(f"Unsafe template destination {out}")
                out.parent.mkdir(parents=True, exist_ok=True)
                text = src.read_text(encoding="utf8")
                if out.name == "controller.sh":
                    text = controller
                if out.name == "instruction.md":
                    text += SHELL_GUIDE
                for key, val in subs.items():
                    text = text.replace(key, val)
                out.write_bytes(text.encode("utf8"))
                if out.suffix == ".sh":
                    out.chmod(0o755)
            path = dest / "environment" / "level" / (r["id"] + ".yaml")
            if path.is_symlink() or not path.resolve().is_relative_to(
                self.output_dir.resolve()
            ):
                raise ValueError("Unsafe level destination")
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(payload)
            tasks.append(name)
        return tasks
