"""Generate five applications and three program-channel information levels."""
import hashlib
import json
import os
import re
import shutil
from concurrent.futures import ThreadPoolExecutor
from threading import Lock
from pathlib import Path

from .portable_inputs import portable_input

APPS = ("darktable", "rawtherapee", "gimp", "inkscape", "blender")
LEVELS = ("L1", "L2", "L3")
VERSIONS = dict(zip(APPS, ("5.6.2", "5.13", "3.2.6", "1.4.4", "4.5.15")))


def copy_input(src, dst):
    """Reuse immutable input bytes where hard links are supported."""
    src, dst = Path(src), Path(dst)
    dst.parent.mkdir(parents=True, exist_ok=True)
    try:
        os.link(src, dst)
    except OSError:
        shutil.copy2(src, dst)


def write_json(path, obj):
    path.write_text(json.dumps(obj, indent=2) + "\n")


class GoldiBenchAdapter:
    def __init__(self, output_dir, *, data_dir, runtime_context, image=None,
                 limit=None, overwrite=False, task_ids=None, apps=None, levels=None,
                 blender_sources=None):
        self.output_dir = Path(output_dir)
        self.data_dir = Path(data_dir)
        self.runtime_context = Path(runtime_context)
        self.image, self.limit, self.overwrite = image, limit, overwrite
        self.task_ids = set(task_ids or [])
        self.apps, self.levels = apps or APPS, levels or LEVELS
        self.blender_sources = Path(blender_sources) if blender_sources else self.data_dir / "portable-blender"
        self._hashes = {}
        self._portable_inputs = {}
        self._portable_lock = Lock()

    def _portable(self, path):
        with self._portable_lock:
            if path not in self._portable_inputs:
                self._portable_inputs[path] = portable_input(path, self.data_dir / "portable-inputs")
            return self._portable_inputs[path]

    def _digest(self, path):
        if path not in self._hashes:
            with path.open("rb") as stream:
                self._hashes[path] = hashlib.file_digest(stream, "sha256").hexdigest()
        return self._hashes[path]

    def run(self):
        manifest = json.loads((self.data_dir / "program-manifest.json").read_text())
        candidates, matched = [], set()
        for app in self.apps:
            if app not in APPS:
                raise ValueError(f"Unknown application: {app}")
            base = self.data_dir / f"bench_b1_{app}"
            frozen = json.loads((base / "FROZEN").read_text())["tasks"]
            rows = [json.loads(s) for s in (base / "tasks.jsonl").read_text().splitlines()]
            for task in rows:
                tid = task["task_id"]
                if not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", tid):
                    raise ValueError(f"Unsafe task id: {tid}")
                gold = base / "tasks" / tid / "program.json"
                if hashlib.sha256(gold.read_bytes()).hexdigest() != frozen[tid]:
                    raise ValueError(f"FROZEN hash mismatch: {app}/{tid}")
                if json.loads(gold.read_text())["program"] != task["program"]:
                    raise ValueError(f"Oracle mismatch: {app}/{tid}")
                for level in self.levels:
                    if level not in LEVELS:
                        raise ValueError(f"Unknown level: {level}")
                    name = f"{app}-{tid}-{level.lower()}"
                    aliases = {tid, f"{app}/{tid}", name}
                    if self.task_ids and not aliases & self.task_ids:
                        continue
                    matched.update(aliases & self.task_ids)
                    candidates.append((app, level, task, base, name))
        if self.task_ids - matched:
            raise ValueError(f"Unknown task IDs: {sorted(self.task_ids - matched)}")
        if self.limit is not None:
            if self.limit < 1:
                raise ValueError("--limit must be positive")
            candidates = candidates[:self.limit]
        def generate(candidate):
            app, level, task, base, name = candidate
            dest = self.output_dir / name
            if dest.exists():
                if not self.overwrite:
                    raise FileExistsError(f"{dest} exists; use --overwrite")
                shutil.rmtree(dest)
            self._generate(dest, app, level, task, base, manifest, name)
        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(generate, candidates))
        print(f"Generated {len(candidates)} program tasks in {self.output_dir}")

    def _generate(self, dest, app, level, task, base, manifest, name):
        source = Path(task["source_path"])
        if source.is_absolute() or ".." in source.parts:
            raise ValueError("Expected a dataset-relative source")
        original_source = self.data_dir / source
        if app == "blender":
            packed = json.loads((self.blender_sources / "manifest.json").read_text())["scenes"][source.as_posix()]
            source = self.blender_sources / packed["file"]
            assert self._digest(original_source) == packed["original_sha256"]
            assert self._digest(source) == packed["portable_sha256"]
        else:
            source = self._portable(original_source)
        source_name = "source" + source.suffix
        allowed = task["modules"] if level in ("L1", "L2") else None
        policy = {"app": app, "level": level, "source_file": source_name,
                  "allowed_modules": allowed}
        env = dest / "environment"
        for entry in ("Dockerfile", "requirements.txt", "LICENSE", "provenance.json",
                      "render_program.py", "scripts", "env", "goldibench"):
            src, target = self.runtime_context / entry, env / entry
            target.parent.mkdir(parents=True, exist_ok=True)
            if src.is_dir():
                shutil.copytree(src, target, copy_function=copy_input,
                                ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            elif entry != "Dockerfile":
                copy_input(src, target)
            else:
                shutil.copy2(src, target)
        with (env / "Dockerfile").open("a") as f:
            f.write(f"\nENV BENCH_APP={app} BENCH_SET=bench_b1_{app}\nCOPY public /workspace/task\n")
        public = env / "public"
        public.mkdir()
        write_json(public / "task.json", policy)
        copy_input(source, public / source_name)
        images = base / "tasks" / task["task_id"]
        copy_input(self._portable(images / "start.png"), public / "start.png")
        if level != "L1":
            copy_input(self._portable(images / "target.png"), public / "target.png")
        tests = dest / "tests"
        reference = tests / "reference"
        reference.mkdir(parents=True)
        for filename in ("start.png", "target.png"):
            copy_input(self._portable(images / filename), reference / filename)
        copy_input(source, reference / source_name)
        write_json(tests / "task.json", policy)
        shutil.copy2(Path(__file__).parent / "task-template/tests/verify.py", tests / "verify.py")
        shutil.copytree(self.runtime_context / "goldibench/bench", tests / "runtime",
                        copy_function=copy_input,
                        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        shutil.copy2(self.runtime_context / "render_program.py", tests / "runtime/render_program.py")
        (tests / "test.sh").write_text("#!/bin/bash\nset -euo pipefail\npython /tests/verify.py\n")
        solution = dest / "solution"
        solution.mkdir()
        write_json(solution / "program.json", task["program"])
        write_json(solution / "input_manifest.json", {
            "app": app, "level": level,
            "files": {p.name: self._digest(p) for p in public.iterdir()},
        })
        shutil.copy2(Path(__file__).parent / "task-template/solution/check_inputs.py", solution / "check_inputs.py")
        (solution / "solve.sh").write_text(
            "#!/bin/bash\nset -euo pipefail\npython /solution/check_inputs.py\n"
            "cp /solution/program.json /workspace/task/program.json\n")
        image_line = f"docker_image = {json.dumps(self.image)}\n" if self.image else ""
        (dest / "task.toml").write_text(
            'version = "1.0"\n\n[task]\n' + f'name = "goldibench/{name}"\n'
            'authors = [{name = "Wang Yang et al."}]\n\n'
            '[metadata]\ncategory = "multimodal"\ndifficulty = "hard"\n'
            f'tags = ["goldibench", "{app}", "program", "{level}"]\n\n'
            '[agent]\ntimeout_sec = 1800\n\n[verifier]\ntimeout_sec = 900\n\n'
            '[environment]\n' + image_line + 'workdir = "/workspace/task"\n'
            'cpus = 4\nmemory_mb = 8192\nstorage_mb = 20480\nbuild_timeout_sec = 3600\n'
            'network_mode = "public"\n\n[environment.env]\n'
            f'BENCH_APP = "{app}"\nBENCH_SET = "bench_b1_{app}"\n')
        if level == "L1":
            goal = task["l1_instruction"] + "\n\nSTART is `start.png`."
        else:
            goal = "Edit START (`start.png`) to match TARGET (`target.png`) as closely as possible."
            goal += (" The target was produced using exactly these tools: " + ", ".join(allowed) + "."
                     if level == "L2" else " Any tool in the application's operation library may be needed.")
        order = (f"{app} applies tools in the order listed. " if app in ("gimp", "inkscape") else
                 "The application uses its fixed pipeline order. ")
        (dest / "instruction.md").write_text(
            f"Work in `/workspace/task` using {app} {VERSIONS[app]}.\n\n{goal}\n\n"
            "Write your full program as a JSON object `{module: {field: value}}` to `program.json`. "
            "Fields you omit keep the upstream defaults. Use each tool at most once. " + order +
            "View the available tool specification with:\n\n```sh\n"
            "python -c 'import json,ops; print(ops.spec_text(json.load(open(\"task.json\"))[\"allowed_modules\"]))'\n"
            "```\n\nRender a preview with `python /opt/goldibench/render_program.py program.json preview.png`. "
            "The verifier re-renders the submitted program; supplied output images are not scored.\n")
        source_hash = self._digest(source)
        write_json(dest / "provenance.json", {
            "dataset_revision": manifest["dataset_revision"], "upstream_task_id": task["task_id"],
            "application": app, "channel": "program", "level": level, "source_sha256": source_hash,
            "source_preparation": ("images packed; paths made portable" if app == "blender" else
                                   "authoring metadata removed" if source != original_source else "original"),
            "upstream_source_sha256": self._digest(original_source),
            "input_metadata_policy": "PNG text chunks and SVG authoring paths removed; rendering data preserved",
            "scope": "Program task adapter; model parity and original four-round agent pending",
        })
