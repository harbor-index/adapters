"""Materialize public Grade-2 rows at a pinned upstream revision."""

import hashlib
import json
import shutil
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.request import urlopen

ROOT = Path(__file__).parent
PIN = json.loads((ROOT / "manifest.json").read_bytes())
PREFIX = "real-braille-images/benchmark/"
URL = f"https://raw.githubusercontent.com/Kartik0806/BrailleBench/{PIN['commit']}/{PREFIX}"


def read(source: Path | None, name: str, digest: str) -> bytes:
    if source is not None:
        data = (source / PREFIX / name).read_bytes()
    else:
        for attempt in range(4):
            try:
                with urlopen(URL + name, timeout=45) as response:
                    data = response.read()
                break
            except OSError:
                if attempt == 3:
                    raise
                time.sleep(2**attempt)
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError(f"Unexpected contents: {name}")
    return data


def rows(source):
    labels = read(source, "labels.jsonl", PIN["labels_sha256"])
    all_rows = list(map(json.loads, labels.splitlines()))
    selected = [r for r in all_rows if r["grade"] == 2]
    if (
        len(all_rows) != 259
        or len(selected) != 44
        or {str(r["id"]) for r in selected} != set(PIN["images"])
    ):
        raise ValueError("Unexpected upstream split")
    return {f"grade-2-{r['id']}": r for r in selected}


def same_tree(existing, expected):
    if not existing.is_dir() or existing.is_symlink():
        return False
    if {p.name for p in existing.iterdir()} != {p.name for p in expected.iterdir()}:
        return False
    for source in expected.iterdir():
        dest = existing / source.name
        if source.is_dir():
            if not same_tree(dest, source):
                return False
        elif (
            dest.is_symlink()
            or not dest.is_file()
            or dest.read_bytes() != source.read_bytes()
        ):
            return False
    return True


def materialize(output, source, name, row, overwrite):
    dest = output / name
    if dest.is_symlink():
        raise ValueError(f"Refusing symlink: {dest}")
    reuse = dest.exists() and not overwrite
    digest = PIN["images"][str(row["id"])]
    if reuse:
        cached = dest / "environment/image.png"
        if cached.parent.is_symlink() or cached.is_symlink() or not cached.is_file():
            raise ValueError(f"Missing or unsafe image: {cached}")
        image = cached.read_bytes()
        if hashlib.sha256(image).hexdigest() != digest:
            raise ValueError(f"Stale image in {dest}; inspect before --overwrite")
    else:
        image = read(source, row["image_path"], digest)
    target = row["ground_truth"].encode("utf8")
    with TemporaryDirectory(dir=output) as temp:
        task = Path(temp) / name
        shutil.copytree(
            ROOT / "task-template", task, ignore=shutil.ignore_patterns("__pycache__")
        )
        toml = task / "task.toml"
        toml.write_bytes(
            toml.read_bytes().replace(
                b"braillebench/template", f"braillebench/{name}".encode()
            )
        )
        (task / "environment/image.png").write_bytes(image)
        (task / "solution/oracle.txt").write_bytes(target)
        (task / "tests/target.txt").write_bytes(target)
        for script in task.glob("*/*.sh"):
            script.write_bytes(script.read_bytes().replace(b"\r\n", b"\n"))
            script.chmod(0o755)
        if reuse:
            if not same_tree(dest, task):
                raise ValueError(
                    f"Stale or modified task: {dest}; inspect before --overwrite"
                )
            return False
        if dest.exists():
            if (
                not (dest / "task.toml").is_file()
                or f'name = "braillebench/{name}"'
                not in (dest / "task.toml").read_text()
            ):
                raise ValueError(f"Not a generated task: {dest}")
            shutil.rmtree(dest)
        task.rename(dest)
    return True


@dataclass
class BraillebenchAdapter:
    output_dir: Path
    source: Path | None = None
    task_ids: list[str] | None = None
    limit: int | None = None
    overwrite: bool = False

    def run(self) -> tuple[int, int]:
        data = rows(self.source)
        names = (
            list(data)
            if self.task_ids is None
            else list(
                dict.fromkeys(
                    name.removeprefix("braillebench/") for name in self.task_ids
                )
            )
        )
        if bad := set(names) - data.keys():
            raise ValueError(f"Unknown task IDs: {sorted(bad)}")
        if self.limit is not None and self.limit < 1:
            raise ValueError("limit must be positive")
        names = names[: self.limit]
        if not names:
            raise ValueError("Select at least one task")
        self.output_dir.mkdir(parents=True, exist_ok=True)

        def render(name):
            return materialize(
                self.output_dir, self.source, name, data[name], self.overwrite
            )

        with ThreadPoolExecutor(max_workers=6) as pool:
            count = sum(pool.map(render, names))
        return count, len(names) - count
