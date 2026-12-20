"""Generate Harbor tasks from AgenticDataBench (246 public data-agent tasks).

Each task gives the agent the contents of one domain folder of the Hugging Face
dataset in /workspace and a written analysis request; the agent saves output
files (CSV, JSON, PNG, TXT, SQLite) there. Harbor copies those files into a
fresh container, where the verifier grades them against the gold files with
upstream's own metric functions (tests/metrics, vendored from the GitHub repo
at a pinned commit). The data is fetched when the image is
built, so the generated task folders stay small.
"""

from __future__ import annotations

import ast
import json
import logging
import os
import random
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from huggingface_hub import HfApi

logger = logging.getLogger(__name__)

TEMPLATE_DIR = Path(__file__).parent / "task-template"

SOURCE_REPO = "https://github.com/AgenticDataBench/AgenticDataBench.git"
SOURCE_COMMIT = "7587cd6e9ee65cb6dfee823ffff4ca9c06dff115"
DATA_REPO = "shawnzzzh/AgenticDataBench"
DATA_REVISION = "3b0ac3fde63fd615de92bf70c1dd93b73f92d92f"

WORK_DIR = "/workspace"

# Tasks left out of the generated dataset, with the reason. Source:
# excluded_tasks.json next to this file; see the README.
EXCLUDED_TASKS: dict[str, str] = json.loads((Path(__file__).parent / "excluded_tasks.json").read_text(encoding="utf-8"))

# Parity subset (`--split parity`): PARITY_SIZE of the kept tasks, spread over
# the domains in proportion to their size (at least 1 each, largest-remainder
# rounding), sampled with one random.Random(PARITY_SEED) over the domains in
# sorted order.
PARITY_SEED = 0
PARITY_SIZE = 50
# The parity subset was drawn before loan_risk_1 was excluded (2026-12-17). It wasn't
# picked, and it stays in the draw's pool so the subset is still the one the parity
# plan names.
PARITY_DRAW_ALSO = frozenset({"loan_risk_1"})
SPLITS = ("full", "parity")

# The prompt upstream's Claude Code and Codex runners send
# (testbed/da_agent/agent/claude_code.py and codex.py, _build_task_prompt).
PROMPT_SUFFIX = (
    "\n\nYou are working in the directory: {work_dir}."
    " All required data files are available in this directory."
    " Complete the task and ensure all output files are saved in this directory."
)
PLOTTING_INSTRUCTIONS = """
### Plotting (REQUIRED)

If you create a matplotlib plot, you MUST call:

    from image import Plotprocess
    Plotprocess.plot_process(fig, "<image_file_name>")

Use ONLY these file names:
{names}

Rules:
- Call AFTER plotting is complete
- Call BEFORE saving the figure
- Use: fig = plt.gcf()
- Replace <image_file_name> with one from the list above

Example:
```python
from image import Plotprocess
import matplotlib.pyplot as plt

# plotting code ...

fig = plt.gcf()
Plotprocess.plot_process(fig, "{first}")
```"""

IMAGE_HELPER = """
# Chart tasks: upstream copies its plot helper (da_agent/configs/scripts/image.py)
# into the work dir; the instruction tells the agent to call it.
COPY image.py /workspace/image.py
"""

COMPARE_IMAGE_RE = re.compile(r"\s*compare_image\(\s*(?:output_file_name\s*=\s*)?['\"]([^'\"]+)['\"]")


def as_list(value) -> list:
    return value if isinstance(value, list) else [value]


def check_files(func: str) -> tuple[str, str | list[str], str | list[str] | None]:
    """(function, output_file_name, gold_file_name) of an eval_func string."""
    call = ast.parse(func.strip(), mode="eval").body
    kwargs = {k.arg: k.value for k in call.keywords}

    def arg(pos: int, name: str):
        node = call.args[pos] if len(call.args) > pos else kwargs.get(name)
        return None if node is None else ast.literal_eval(node)

    return call.func.id, arg(0, "output_file_name"), arg(1, "gold_file_name")


@dataclass
class DataFile:
    repo_path: str
    rel_path: str
    size: int
    hash_kind: str
    hash: str


def output_name_note(question, outputs, eval_funcs):
    """The sentence added to a prompt whose question never names a graded output.

    Upstream's checks read each output by file name, and 11 tasks at 7587cd6
    (healthcare_11, 12, 14-20, social_network_24, sports_11) ask for a result
    without naming the file, or for SQLite the table, that their check reads.
    An agent that names its file itself scores 0 however good the answer
    (claude-opus-5-5 scored 0 on all 11 for that reason). The Harbor adapter
    and the fork's runner add the same sentence, so both sides of parity send
    the same prompt; every other task's prompt is unchanged.
    """
    tables = {}
    for func in eval_funcs:
        try:
            call = ast.parse(func.strip(), mode="eval").body
        except SyntaxError:
            continue
        if not (isinstance(call, ast.Call) and getattr(call.func, "id", None) == "compare_sqlite"):
            continue
        kwargs = {k.arg: k.value for k in call.keywords}
        out = kwargs.get("output_file_name", call.args[0] if call.args else None)
        schema = kwargs.get("specified_schema")
        if out is None or schema is None:
            continue
        try:
            out, schema = ast.literal_eval(out), ast.literal_eval(schema)
        except ValueError:
            continue
        if isinstance(out, str) and isinstance(schema, dict):
            tables.setdefault(os.path.basename(out), []).extend(str(t) for t in schema)
    parts = []
    for output in outputs:
        name = os.path.basename(output)
        if name in question:
            continue
        unnamed = [t for t in tables.get(name, []) if t not in question]
        if unnamed:
            name += f" (table{'s' if len(unnamed) > 1 else ''} {', '.join(unnamed)})"
        parts.append(name)
    return f" Save the result as {' and '.join(parts)}." if parts else ""


@dataclass
class AdbTask:
    config: dict

    @property
    def id(self) -> str:
        return self.config["id"]

    @property
    def domain(self) -> str:
        """Folder under datasets/ (e.g. "agriculture", or "loan_risk/loan_risk_1")."""
        return self.config["domain"]

    @property
    def outputs(self) -> list[str]:
        return as_list(self.config["output_file_name"])

    @property
    def image_outputs(self) -> list[str]:
        """Charts graded by compare_image: upstream's image_post_process files.

        Upstream's runners pass the agent the plot helper and the plotting
        instructions for the outputs named in a task's post_process_func. The
        names here are the first argument of each compare_image check, which
        gives the same list for all 40 chart tasks, and the oracle needs those
        checks anyway to find each chart's gold file.
        """
        names = []
        for func in as_list(self.config["eval_func"]):
            m = COMPARE_IMAGE_RE.match(func)
            if m:
                names.append(m.group(1))
        return names

    @property
    def references(self) -> dict[str, str]:
        """Output name -> the gold file the oracle writes under that name.

        Each check names the output it grades and the gold file it compares it
        with. A list of gold files holds accepted variants of the answer, and
        the first is upstream's reference answer. A task can list more gold
        files than outputs: the other variants, or the candidates that
        compare_csv's `alternatives` reads. They stay in tests/gold. A check
        with no gold file, or compare_predictions (its gold file holds the
        labels, not an answer), gives its output no reference answer.
        """
        refs: dict[str, str] = {}
        for func in as_list(self.config["eval_func"]):
            name, output, gold = check_files(func)
            if name == "compare_predictions" or gold is None:
                continue
            gold = as_list(gold)[0]
            for o in as_list(output):
                if refs.setdefault(o, gold) != gold:
                    raise ValueError(f"{self.id}: checks compare {o} with both {refs[o]} and {gold}")
        return refs


class AgenticDataBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        source_dir: Path | None = None,
        include_excluded: bool = False,
        split: str = "full",
    ):
        if split not in SPLITS:
            raise ValueError(f"Unknown split {split!r}; expected one of {SPLITS}")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = set(task_ids) if task_ids else None
        self.source_dir = Path(source_dir) if source_dir else None
        self.include_excluded = include_excluded
        self.split = split
        self._tmp: tempfile.TemporaryDirectory | None = None

    # ------------------------------------------------------------------ sources
    def _source(self) -> Path:
        """Local checkout of the AgenticDataBench GitHub repo at SOURCE_COMMIT."""
        if self.source_dir is not None:
            self.check_source_commit(self.source_dir)
            return self.source_dir
        self._tmp = tempfile.TemporaryDirectory(prefix="agenticdatabench-")
        repo = Path(self._tmp.name) / "AgenticDataBench"
        for cmd in (
            ["git", "init", "-q", str(repo)],
            ["git", "-C", str(repo), "remote", "add", "origin", SOURCE_REPO],
            ["git", "-C", str(repo), "fetch", "-q", "--depth", "1", "origin", SOURCE_COMMIT],
            ["git", "-C", str(repo), "checkout", "-q", "FETCH_HEAD"],
        ):
            subprocess.run(cmd, check=True)
        return repo

    @staticmethod
    def check_source_commit(source: Path) -> None:
        """A --source-dir must be a git checkout of SOURCE_COMMIT whose tasks and gold
        files are as committed: tasks generated from another commit would carry that
        commit's gold files under this adapter's pin."""

        def git(*args: str) -> subprocess.CompletedProcess:
            return subprocess.run(["git", "-C", str(source), *args], capture_output=True, text=True)

        head = git("rev-parse", "HEAD")
        if head.returncode != 0:
            raise RuntimeError(f"--source-dir {source} is not a git checkout; it must be AgenticDataBench at {SOURCE_COMMIT}")
        if head.stdout.strip() != SOURCE_COMMIT:
            raise RuntimeError(
                f"--source-dir {source} is at {head.stdout.strip()}, not the pinned {SOURCE_COMMIT}"
                f" (git -C {source} checkout {SOURCE_COMMIT})"
            )
        changed = git("status", "--porcelain", "--", "testbed/tasks", "testbed/gold").stdout.strip()
        if changed:
            raise RuntimeError(f"--source-dir {source} has local changes under testbed/tasks or testbed/gold:\n{changed}")

    @staticmethod
    def _data_files() -> dict[str, list[DataFile]]:
        """Files of the pinned dataset revision, grouped by domain folder."""
        by_domain: dict[str, list[DataFile]] = {}
        for entry in HfApi().list_repo_tree(
            DATA_REPO, repo_type="dataset", revision=DATA_REVISION, recursive=True, path_in_repo="datasets"
        ):
            if not hasattr(entry, "size") or entry.size is None:
                continue  # a folder
            parts = entry.path.split("/")
            # datasets/<domain>/...; loan_risk tasks use datasets/loan_risk/<task>/...
            depth = 3 if parts[1] == "loan_risk" else 2
            domain = "/".join(parts[1:depth])
            rel = "/".join(parts[depth:])
            if entry.lfs is not None:
                kind, digest = "sha256", entry.lfs.sha256
            else:
                kind, digest = "gitsha1", entry.blob_id
            by_domain.setdefault(domain, []).append(DataFile(entry.path, rel, entry.size, kind, digest))
        return by_domain

    def load_tasks(self, source: Path) -> list[AdbTask]:
        lines = (source / "testbed" / "tasks" / "dev.jsonl").read_text(encoding="utf-8").splitlines()
        tasks = [AdbTask(json.loads(line)) for line in lines if line.strip()]
        if len(tasks) != 246:
            raise RuntimeError(f"Expected 246 tasks in dev.jsonl, found {len(tasks)}")
        return tasks

    @staticmethod
    def parity_ids(ids: list[str]) -> set[str]:
        """The parity subset, from the ids of the kept (non-excluded) tasks.

        A task's domain is its id without the trailing number (loan_risk_12 ->
        loan_risk), which matches the top-level folder of its data.
        """
        by_domain: dict[str, list[str]] = {}
        for i in ids:
            by_domain.setdefault(re.sub(r"_\d+$", "", i), []).append(i)
        total = sum(len(v) for v in by_domain.values())
        quota = {d: PARITY_SIZE * len(v) / total for d, v in by_domain.items()}
        counts = {d: max(1, int(q)) for d, q in quota.items()}
        # Settle the rounding: add to the domain furthest below its share, or
        # take from the one furthest above it, never below 1 (ties: the larger
        # domain gains first and loses last, then by name).
        while sum(counts.values()) < PARITY_SIZE:
            d = min(by_domain, key=lambda d: (counts[d] - quota[d], -len(by_domain[d]), d))
            counts[d] += 1
        while sum(counts.values()) > PARITY_SIZE:
            d = max((d for d in by_domain if counts[d] > 1), key=lambda d: (counts[d] - quota[d], -len(by_domain[d]), d))
            counts[d] -= 1
        rng = random.Random(PARITY_SEED)
        picked: set[str] = set()
        for d in sorted(by_domain):
            picked.update(rng.sample(sorted(by_domain[d]), counts[d]))
        return picked

    def _selected(self, tasks: list[AdbTask]) -> list[AdbTask]:
        parity = None
        if self.split == "parity":
            parity = self.parity_ids([t.id for t in tasks if t.id not in EXCLUDED_TASKS or t.id in PARITY_DRAW_ALSO])
            assert not parity & EXCLUDED_TASKS.keys(), sorted(parity & EXCLUDED_TASKS.keys())
        if self.task_ids is not None:
            # A requested task that would not be generated is an error, not 0 tasks.
            unknown = sorted(self.task_ids - {t.id for t in tasks})
            if unknown:
                raise ValueError(f"--task-ids: no such task at {SOURCE_COMMIT[:7]}: {unknown}")
            excluded = sorted(self.task_ids & EXCLUDED_TASKS.keys())
            if excluded and not self.include_excluded:
                raise ValueError(f"--task-ids: excluded (see excluded_tasks.json; --include-excluded generates them): {excluded}")
            outside = sorted(self.task_ids - parity) if parity is not None else []
            if outside:
                raise ValueError(f"--task-ids: not in the parity split: {outside}")
        out = []
        for t in tasks:
            if t.id in EXCLUDED_TASKS and not self.include_excluded:
                continue
            if parity is not None and t.id not in parity:
                continue
            if self.task_ids is not None and t.id not in self.task_ids:
                continue
            out.append(t)
        if self.limit is not None:
            out = out[: self.limit]
        return out

    # --------------------------------------------------------------- rendering
    @staticmethod
    def instruction(task: AdbTask) -> str:
        text = task.config["question"] + PROMPT_SUFFIX.format(work_dir=WORK_DIR)
        text += output_name_note(task.config["question"], task.outputs, as_list(task.config["eval_func"]))
        images = task.image_outputs
        if images:
            text += PLOTTING_INSTRUCTIONS.format(names=", ".join(images), first=images[0])
        return text

    @staticmethod
    def artifacts(task: AdbTask) -> list[str]:
        """The files the separate verifier gets, as paths in the agent's container.

        Every output the task asks for (the grader reads each one from the work
        dir by base name), plus the plot data next to each graded chart:
        compare_image reads <chart>.json and <chart>.npy, which
        Plotprocess.plot_process writes beside the chart.
        """
        names = [Path(o).name for o in task.outputs]
        for img in task.image_outputs:
            stem = Path(img).stem
            names += [stem + ".json", stem + ".npy"]
        return [f"{WORK_DIR}/{n}" for n in dict.fromkeys(names)]

    @staticmethod
    def resources(files: list[DataFile]) -> tuple[int, int]:
        """(memory_mb, storage_mb) for a task, from its input data.

        Upstream runs the agent container without limits; these leave room to
        load the largest input with pandas and keep the data plus outputs on disk.
        """
        largest = max(f.size for f in files) / 2**20
        total = sum(f.size for f in files) / 2**20
        if largest <= 200:
            memory = 4096
        elif largest <= 1024:
            memory = 8192
        else:
            memory = 16384
        storage = max(10240, int((2 * total + 8192) // 1024 + 1) * 1024)
        return memory, storage

    @staticmethod
    def _render(path: Path, **values: str) -> None:
        text = path.read_text(encoding="utf-8")
        for key, value in values.items():
            text = text.replace("{" + key + "}", value)
        path.write_text(text, encoding="utf-8")

    def generate_task(self, task: AdbTask, source: Path, files: list[DataFile]) -> None:
        final_dir = self.output_dir / task.id
        if final_dir.exists() and not self.overwrite:
            logger.info("Skipping %s (exists; use --overwrite)", task.id)
            return
        # Build in a staging folder and move it into place only when complete, so a
        # task that fails a check leaves no partial folder for a later run to skip.
        task_dir = self.output_dir / f".{task.id}.partial"
        if task_dir.exists():
            shutil.rmtree(task_dir)
        try:
            self._build_task(task, source, files, task_dir)
        except BaseException:
            shutil.rmtree(task_dir, ignore_errors=True)
            raise
        if final_dir.exists():
            shutil.rmtree(final_dir)
        task_dir.rename(final_dir)

    def _build_task(self, task: AdbTask, source: Path, files: list[DataFile], task_dir: Path) -> None:
        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

        # No newline at the end: Harbor sends instruction.md to the agent as it
        # is, and upstream's prompt doesn't end with one.
        (task_dir / "instruction.md").write_text(self.instruction(task), encoding="utf-8")

        env = task_dir / "environment"
        manifest = "".join(
            f"{DATA_REVISION}\t{f.repo_path}\t{f.rel_path}\t{f.size}\t{f.hash_kind}\t{f.hash}\n"
            for f in sorted(files, key=lambda f: f.repo_path)
        )
        (env / "data_manifest.tsv").write_text(manifest, encoding="utf-8")
        images = task.image_outputs
        if not images:
            (env / "image.py").unlink()
        self._render(env / "Dockerfile", domain=task.domain, image_helper=IMAGE_HELPER if images else "")

        memory, storage = self.resources(files)
        out_types = sorted({Path(o).suffix.lstrip(".").lower() for o in task.outputs})
        domain_keyword = task.domain.split("/")[0]
        self._render(
            task_dir / "task.toml",
            task_id=task.id,
            domain_keyword=domain_keyword,
            extra_keywords=", \"charts\"" if images else "",
            output_types=", ".join(f'"{t}"' for t in out_types),
            artifacts=", ".join(json.dumps(a) for a in self.artifacts(task)),
            memory_mb=str(memory),
            storage_mb=str(storage),
        )

        # Verifier: the task's eval config and its gold files.
        gold_src = source / "testbed" / "gold" / task.id
        tests = task_dir / "tests"
        config = {k: task.config[k] for k in ("id", "domain", "output_file_name", "gold_file_name", "eval_func")}
        (tests / "task_config.json").write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        shutil.copytree(gold_src, tests / "gold")

        # Oracle: under each output name, the gold file its check compares it
        # with, plus the plot data next to each graded chart.
        refs = task.references
        unlisted = [o for o in refs if o not in task.outputs]
        if unlisted:
            raise ValueError(f"{task.id}: checks grade {unlisted}, which output_file_name does not list")
        missing = [o for o in task.outputs if o not in refs]
        if missing:
            if task.id not in EXCLUDED_TASKS:
                raise ValueError(f"{task.id}: no check compares {missing} with a gold answer, so the oracle has none")
            logger.warning("%s: no reference answer for %s; the oracle leaves it out (excluded task)", task.id, missing)
        out = task_dir / "solution" / "output"
        out.mkdir(parents=True)
        for o, g in refs.items():
            if Path(o).suffix != Path(g).suffix:
                raise ValueError(f"{task.id}: output {o} and gold {g} have different types")
            shutil.copy2(gold_src / Path(g).name, out / Path(o).name)
        for img in images:
            g = Path(refs[img])
            for ext in (".json", ".npy"):
                src = gold_src / (g.stem + ext)
                if not src.exists():
                    raise FileNotFoundError(f"{task.id}: no plot data {src.name} for {img}")
                if Path(img).stem + ext in task.outputs:
                    raise ValueError(f"{task.id}: plot data for {img} clashes with a graded output")
                shutil.copy2(src, out / (Path(img).stem + ext))

        for script in ("solution/solve.sh", "tests/test.sh"):
            (task_dir / script).chmod(0o755)

    def run(self) -> None:
        source = self._source()
        try:
            selected = self._selected(self.load_tasks(source))
            data = self._data_files()
            self.output_dir.mkdir(parents=True, exist_ok=True)
            for task in selected:
                if task.domain not in data:
                    raise RuntimeError(f"{task.id}: no data for domain {task.domain}")
                self.generate_task(task, source, data[task.domain])
            logger.info("Wrote %d tasks to %s", len(selected), self.output_dir)
        finally:
            if self._tmp is not None:
                self._tmp.cleanup()
