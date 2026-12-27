"""Convert WTM's released records without rebuilding its corpus."""
from __future__ import annotations
import hashlib
import json
import re
import shutil
from importlib.resources import files
from pathlib import Path
import pyarrow.parquet as pq

UPSTREAM_COMMIT = "83d45ae601f3241ac7246613c67b765e48f93c06"
DATASET_REVISION = "c565125154df4a197611847d4a3197909f75d9b4"
HARBOR_VERSION = "0.27.0"
PACKAGE = Path(__file__).parent
TEMPLATE = PACKAGE / "task-template"


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def source_sha256(path):
    """Hash canonical Git text regardless of a Windows checkout's CRLF setting."""
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()


def copy_text(source, destination):
    Path(destination).write_bytes(Path(source).read_bytes().replace(b"\r\n", b"\n"))


def write_text(path, value):
    # Explicit bytes avoid OS-dependent newline translation in generated tasks.
    path.write_bytes(value.encode("utf8"))


def task_slug(upstream_id):
    if not re.fullmatch(r"Backward_EnronFuse\.\d+", upstream_id):
        raise ValueError(f"Unexpected upstream ID: {upstream_id}")
    return "wtm-bench-" + upstream_id.rsplit(".", 1)[1]


def write_json(path, data):
    write_text(path, json.dumps(data, indent=2, ensure_ascii=False) + "\n")


def validate_selectors(split, task_ids, limit):
    if split not in ("bench", "parity"):
        raise ValueError("--split must be bench or parity")
    if split == "parity" and (task_ids is not None or limit is not None):
        raise ValueError("--split parity cannot be combined with --task-ids or --limit; it selects the fixed 15 tasks")
    if limit is not None and limit < 1:
        raise ValueError("--limit must be positive")


def load_parity_ids():
    """Read the sole subset definition from the installed package."""
    groups = json.loads(files("wtm_bench").joinpath("parity-subset.json").read_text(encoding="utf8"))
    if (not isinstance(groups, dict) or len(groups) != 5
            or any(not isinstance(ids, list) or len(ids) != 3 for ids in groups.values())):
        raise ValueError("Parity subset must contain five categories with three tasks each")
    ids = [task_id for group in groups.values() for task_id in group]
    if any(not isinstance(task_id, str) for task_id in ids) or len(set(ids)) != 15:
        raise ValueError("Parity subset must contain 15 distinct upstream task IDs")
    return ids


def select_tasks(rows, expected, split="bench", task_ids=None, limit=None):
    validate_selectors(split, task_ids, limit)
    rows = sorted(rows, key=lambda r: int(r["extra_info"]["task"].rsplit(".", 1)[1]))
    requested_ids = load_parity_ids() if split == "parity" else task_ids
    if requested_ids:
        requested = set(requested_ids)
        unknown = requested - expected
        if unknown:
            raise ValueError(f"Unknown task IDs: {sorted(unknown)}")
        rows = [r for r in rows if r["extra_info"]["task"] in requested]
    if limit is not None:
        rows = rows[:limit]
    return rows


class WTMBenchAdapter:
    def __init__(self, output_dir, upstream_dir, bench_parquet, limit=None,
                 task_ids=None, overwrite=False, split="bench"):
        self.output_dir = Path(output_dir).resolve()
        self.upstream_dir = Path(upstream_dir).resolve()
        self.bench_parquet = Path(bench_parquet).resolve()
        self.limit = limit
        self.task_ids = task_ids
        self.overwrite = overwrite
        self.split = split

    def run(self):
        validate_selectors(self.split, self.task_ids, self.limit)
        pins = json.loads((PACKAGE / "source-lock.json").read_text(encoding="utf8"))
        if sha256(self.bench_parquet) != pins["bench_parquet_sha256"]:
            raise ValueError("Bench parquet does not match the pinned dataset revision")
        for name, digest in pins["source_sha256"].items():
            if source_sha256(self.upstream_dir / name) != digest:
                raise ValueError(f"Pinned upstream file changed: {name}")
        rows = pq.read_table(self.bench_parquet).to_pylist()
        expected = set(pins["task_ids"])
        ids = [r["extra_info"]["task"] for r in rows]
        if len(rows) != 150 or len(set(ids)) != 150 or set(ids) != expected:
            raise ValueError("Expected the exact 150-task public bench ID set")
        if any(r["extra_info"]["level"] != 5 for r in rows):
            raise ValueError("Only the Level 5 bench split is supported")
        rows = select_tasks(rows, expected, self.split, self.task_ids, self.limit)
        # Only replace tasks previously generated here; never delete arbitrary output paths.
        if self.output_dir.exists() and any(self.output_dir.iterdir()):
            marker = self.output_dir / "generation-manifest.json"
            if not self.overwrite or not marker.is_file():
                raise FileExistsError("Use a clean directory, or --overwrite on this adapter's output")
            old = json.loads(marker.read_text(encoding="utf8"))
            allowed = {x["directory"] for x in old["tasks"]} | {marker.name}
            if any(p.name not in allowed for p in self.output_dir.iterdir()):
                raise ValueError("Refusing to overwrite a directory with unrelated files")
            for record in old["tasks"]:
                child = self.output_dir / record["directory"]
                if child.resolve().parent != self.output_dir or child.is_symlink():
                    raise ValueError("Unsafe generated task path")
                if child.exists():
                    shutil.rmtree(child)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        manifest = {
            "upstream_commit": UPSTREAM_COMMIT, "dataset_revision": DATASET_REVISION,
            "harbor_version": HARBOR_VERSION, "split": self.split, "level": 5,
            "expected_full_count": 150, "tasks": [],
        }
        if self.split == "parity":
            manifest["source_split"] = "bench"
        for row in rows:
            manifest["tasks"].append(self.generate_task(row, pins))
        write_json(self.output_dir / "generation-manifest.json", manifest)
        print(f"Generated {len(rows)} distinct Level 5 tasks in {self.output_dir}")

    def generate_task(self, row, pins):
        info = row["extra_info"]
        task_id = info["task"]
        slug = task_slug(task_id)
        dest = self.output_dir / slug
        shutil.copytree(TEMPLATE, dest, ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        for file in dest.rglob('*'):
            if file.is_file():
                copy_text(file, file)
        env, tests, solution = (dest / name for name in ("environment", "tests", "solution"))
        for src, out in ((info["file_path"], env / "input.xlsx"),
                         (info["initial_filepath"], tests / "initial.xlsx"),
                         (info["gt_filepath"], tests / "target.xlsx")):
            source = (self.upstream_dir / src).resolve()
            if not source.is_relative_to(self.upstream_dir) or sha256(source) != pins["workbook_sha256"][src]:
                raise ValueError(f"Unpinned workbook: {src}")
            shutil.copyfile(source, out)
        copy_text(self.upstream_dir / "grader/scorer_v2.py", tests / "scorer_v2.py")
        copy_text(PACKAGE / "scoring.py", tests / "scoring.py")
        copy_text(self.upstream_dir / "python_tool_server/executor.py", env / "executor.py")
        for folder in (env, tests, solution):
            copy_text(self.upstream_dir / "LICENSE", folder / "WTM-CODE-LICENSE")
            copy_text(PACKAGE / "DATA-LICENSE", folder / "WTM-DATA-LICENSE")
        # extra_info and rollouts contain target paths/answers: never put them in the image.
        write_json(env / "prompt.json", row["prompt"])
        instruction = "\n\n".join(m["content"] for m in row["prompt"])
        instruction += "\n\nWorkbook location: /workspace/workbook.xlsx (sheet.xlsx is an alias). Save edits there.\n"
        write_text(dest / "instruction.md", instruction)
        config = (TEMPLATE / "task.toml").read_text(encoding="utf8")
        write_text(dest / "task.toml", config.replace("{{TASK_NAME}}", "microsoft/" + slug))
        oracle = PACKAGE / "oracles" / (slug + ".json")
        if not oracle.is_file():
            raise FileNotFoundError(f"No executable oracle operations: {task_id}")
        copy_text(oracle, solution / "operations.json")
        return {"upstream_id": task_id, "name": "microsoft/" + slug,
                "directory": slug, "input_sha256": sha256(env / "input.xlsx"),
                "prompt_sha256": sha256(env / "prompt.json"),
                "oracle_sha256": sha256(solution / "operations.json")}
