"""Translate WhatWorkedBench data into isolated, budgeted Harbor episodes."""

import gzip
import hashlib
import io
import json
import re
import shutil
import tarfile
import time
from dataclasses import dataclass
from http.client import IncompleteRead
from pathlib import Path
from urllib.request import urlopen

REVISION = "ddb68ea0f59965d2270b0334ed1fb1b4de56dd8c"
URL = f"https://codeload.github.com/EthanNing/WhatWorkedBench/tar.gz/{REVISION}"
SHA256 = "e9953dc36d74c9f38e6b0761bee2f2d7e7843cec5962f0b74db71d6039070ccc"
SUBSETS = {
    "parity": {"spambase", "scifact__d6", "graph_lesmis__d6"},
    "sanity": {"airfoil", "seeds", "co2__d6", "astronaut__d6", "mitdb_100__d6"},
}
TEMPLATE = Path(__file__).with_name("task-template")


def slug(name):
    return re.sub("[^a-z0-9]+", "-", name.lower()).strip("-")


def budget_for(task):
    if task["dimensions"] == 4:
        return 8
    return 32 if task["family"] in {"beat_detection", "graph_link_prediction"} else 20


def download_archive():
    for attempt in range(3):
        try:
            with urlopen(URL, timeout=120) as response:
                return response.read()
        except (OSError, IncompleteRead) as exc:
            if attempt == 2:
                raise RuntimeError(
                    f"Download failed. Pass {URL} locally with --archive."
                ) from exc
            time.sleep(2**attempt)


@dataclass
class WhatWorkedBenchAdapter:
    output_dir: Path
    archive: Path | None = None
    task_ids: list[str] | None = None
    limit: int | None = None
    overwrite: bool = False
    split: str = "full"

    def run(self):
        raw = self.archive.read_bytes() if self.archive else download_archive()
        if hashlib.sha256(raw).hexdigest() != SHA256:
            raise ValueError(f"Unexpected archive checksum for {REVISION}")
        # Decompress once because each task needs several nonconsecutive members.
        with tarfile.open(
            fileobj=io.BytesIO(gzip.decompress(raw)), mode="r:"
        ) as archive:
            # Read only named files. Never extract paths or links from the archive.
            def read(path):
                return archive.extractfile(f"WhatWorkedBench-{REVISION}/{path}").read()

            tasks = json.loads(read("benchmark/manifest.json"))["instances"]
            if self.split != "full":
                selected = SUBSETS[self.split]
                tasks = [t for t in tasks if t["instance"] in selected]
                if len(tasks) != len(selected):
                    raise ValueError(
                        f"Incomplete {self.split} subset in pinned manifest"
                    )
            if len({slug(t["instance"]) for t in tasks}) != len(tasks):
                raise ValueError("Duplicate task name")
            if self.task_ids:
                lookup = {
                    key: t
                    for t in tasks
                    for key in (t["instance"], slug(t["instance"]))
                }
                missing = set(self.task_ids) - lookup.keys()
                if missing:
                    raise ValueError(f"Unknown IDs in {self.split}: {sorted(missing)}")
                tasks = list(
                    {lookup[k]["instance"]: lookup[k] for k in self.task_ids}.values()
                )
            tasks = tasks[: self.limit]
            # Harbor discovers every task in the directory. Never silently mix splits
            # or remove unrelated tasks when regenerating a smaller selection.
            selected_dirs = {slug(task["instance"]) for task in tasks}
            existing = {p.parent.name for p in self.output_dir.glob("*/task.toml")}
            if existing - selected_dirs:
                raise ValueError(
                    f"{self.output_dir} contains tasks outside this selection. "
                    "Use a separate --output-dir for each split, even with --overwrite."
                )
            self.output_dir.mkdir(parents=True, exist_ok=True)
            for task in tasks:
                self._write(task, read)

    def _write(self, task, read):
        name = task["instance"]
        dest = self.output_dir / slug(name)
        if dest.is_symlink():
            raise ValueError(f"Refusing a symlink destination: {dest}")
        if dest.exists():
            if not self.overwrite:
                raise FileExistsError(f"{dest} exists. Use --overwrite to regenerate.")
            if not (dest / "task.toml").is_file():
                raise ValueError(f"Refusing to replace a non-task directory: {dest}")
            shutil.rmtree(dest)
        public = read(f"benchmark/public/tasks/{name}.json")
        reference = read(f"benchmark/evaluator/references/{name}.json")
        truth = json.loads(reference)["truth"]
        dim = task["dimensions"]
        budget = budget_for(task)
        anchors = [{"mask": m, "utility": truth[m]} for m in ("0" * dim, "1" * dim)]
        variant = "four" if dim == 4 else "six"
        system = read(f"benchmark/prompts/{variant}_system.txt").decode().strip()
        prompt = (
            read(f"benchmark/prompts/{variant}_prompt.txt")
            .decode()
            .format(
                budget=budget, anchors=json.dumps(anchors), task=public.decode().strip()
            )
        )
        shutil.copytree(TEMPLATE, dest, ignore=shutil.ignore_patterns("__pycache__"))
        config = dest / "task.toml"
        config.write_text(
            config.read_text()
            .replace("@NAME@", slug(name))
            .replace("@INSTANCE@", name)
            .replace("@BUDGET@", str(budget))
        )
        instruction = dest / "instruction.md"
        instruction.write_text(
            instruction.read_text().replace("@PROMPT@", system + "\n\n" + prompt)
        )
        env = dest / "environment"
        broker = env / "broker"
        # A host-side tool runner reads the original roles without the shell appendix.
        messages = [
            {"role": "system", "content": system},
            {"role": "user", "content": prompt},
        ]
        (env / "messages.json").write_text(json.dumps(messages, ensure_ascii=False))
        (env / "public.json").write_bytes(public)
        helpers = read("whatworkedbench/helpers.py")
        (env / "wwb_helpers.py").write_bytes(helpers)
        (broker / "wwb_helpers.py").write_bytes(helpers)
        (broker / "episode.py").write_bytes(read("whatworkedbench/episode.py"))
        (broker / "reference.json").write_bytes(reference)
        (broker / "budget").write_text(str(budget))
        (dest / "solution/truth.json").write_text(json.dumps(truth))
        for filename in ("LICENSE", "NOTICE"):
            (dest / filename).write_bytes(read(filename))
        (dest / "source.json").write_bytes(read(f"benchmark/sources/{name}.json"))
