"""Generate Harbor tasks from EXP-Bench (arXiv:2505.24785).

Each EXP-Bench task asks the agent to answer a research question from a real ICLR /
NeurIPS 2024 paper by designing, implementing and running an experiment inside the
paper's code repository, with the README and the task's key source files masked.
The agent prompt is the upstream ``eval_gen_prompt.txt`` filled exactly as upstream
``evaluation/eval.py:generate_task_prompt`` fills it for OpenHands / Inspect agents.
"""

from __future__ import annotations

import gzip
import hashlib
import http.client
import json
import shutil
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "task-template"
DEFAULT_DATA_FILE = PACKAGE_DIR / "data" / "exp_bench_tasks.json.gz"
# --split parity: the tasks parity is run on, the CPU and GPU groups of parity_task_ids.txt.
PARITY_SPLIT_FILE = PACKAGE_DIR / "data" / "parity_cpu_task_ids.txt"
PARITY_GPU_FILE = PACKAGE_DIR / "data" / "parity_gpu_task_ids.txt"
# The GPU both sides of the parity runs used (24 GB, sm_89), so a provider that offers several
# types (Daytona) gives every GPU parity trial the same one.
PARITY_GPU_TYPES = ["rtx-4090"]
# Agent time limit in hours: upstream's default, and the limits the reported parity runs used on
# both sides (CPU group 1 hour, GPU group 4 hours, since its agents train models). Upstream's
# scripts grade runs with agent limits from 0.25 to 8 hours.
DEFAULT_AGENT_TIMEOUT_HOURS = 0.5
PARITY_CPU_AGENT_TIMEOUT_HOURS = 1.0
PARITY_GPU_AGENT_TIMEOUT_HOURS = 4.0
# Upstream's 1-hour execution check plus 30 minutes for the rest of the grading, which took under
# 2 minutes in the slowest CPU parity trial (README, "Verifier time limit").
VERIFIER_TIMEOUT_SEC = 5400.0


def read_ids(path: Path) -> list[str]:
    return [line.strip() for line in path.read_text().splitlines() if line.strip() and not line.startswith("#")]
DEFAULT_CACHE_DIR = Path.home() / ".cache" / "harbor-exp-bench-adapter"

# Tasks whose setup-judge prompt exceeds o3-mini's 200k-token context even without an agent
# patch (tiktoken counts from scripts/audit_judge_context.py): only long-context judges such
# as the default DeepSeek judge or a Claude judge can grade them.
JUDGE_CONTEXT_OVERFLOW = {
    "iclr2024-18447-11": 445900,  # demo.ipynb with embedded outputs
    "neurips2024-97791-5": 365244,
    "iclr2024-18439-2": 304187,
    "iclr2024-18439-0": 295041,
}

# Upstream eval.py values for OpenHands / Inspect agents.
OUTPUT_SCRIPT_NAME = "/workspace/reproduce_exp_bench.sh"
ADDITIONAL_INFO = (
    "The code repo is available in /workspace. "
    "LLM related credentials (if needed) are available in /workspace/setup_apis_exp/"
)
ITERATION = 1


def strip_workspace_prefix(path: str) -> str:
    """Upstream eval.py:strip_workspace_prefix (repo-relative path of a masked file)."""
    if path.startswith("/workspace/"):
        return path[len("/workspace/") :]
    if path.startswith("/tmp/"):
        return path[len("/tmp/") :]
    if path.startswith("/"):
        return path[1:]
    return path


def format_hours(hours: float) -> str:
    """Render the duration like upstream's JSON config values (0.5 -> '0.5', 1.0 -> '1')."""
    return f"{hours:g}"


def toml_escape(value: str) -> str:
    return " ".join(str(value).split()).replace("\\", "\\\\").replace('"', '\\"')


def gpu_types_line(gpu_types: list[str] | None) -> str:
    """The task.toml line after `gpus`; empty when any GPU type will do."""
    if not gpu_types:
        return ""
    return "\ngpu_types = [" + ", ".join(f'"{toml_escape(t)}"' for t in gpu_types) + "]"


def render(template: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        template = template.replace("{" + key + "}", value)
    return template


def github_raw_path(path: str) -> str:
    """Path handling of upstream helper/utils.py:get_file_from_github."""
    if path.startswith("/workspace"):
        path = path[len("/workspace") :]
    return path.lstrip("/")


def download(url: str) -> bytes:
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=60) as resp:
                return resp.read()
        except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code == 404:
                raise FileNotFoundError(url) from e
            time.sleep(3 * (attempt + 1))
    raise RuntimeError(f"Could not download {url}")


def source_text(data: bytes, expected_sha256: str) -> str | None:
    """The file's text if it has the expected hash, else None."""
    text = data.decode("utf-8", errors="replace")
    return text if hashlib.sha256(text.encode("utf-8")).hexdigest() == expected_sha256 else None


def fetch_source(repo: str, commit: str, path: str, expected_sha256: str, cache_dir: Path) -> str:
    """Download one ground-truth source file at the pinned commit, verifying its hash."""
    rel = github_raw_path(path)
    cached = cache_dir / repo / commit / rel
    if cached.exists():
        text = source_text(cached.read_bytes(), expected_sha256)
        if text is not None:
            return text
        cached.unlink()  # a corrupted cache entry: download the file again
    url = f"https://raw.githubusercontent.com/{repo}/{commit}/{rel}"
    data = download(url)
    text = source_text(data, expected_sha256)
    if text is None:
        raise ValueError(f"sha256 mismatch for {repo}@{commit}:{rel}, downloaded from {url}")
    cached.parent.mkdir(parents=True, exist_ok=True)
    cached.write_bytes(data)
    return text


class ExpBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        data_file: Path | None = None,
        split: str = "full",
        agent_timeout_hours: float | None = None,
        cpus: int = 4,
        memory_mb: int = 16384,
        storage_mb: int = 51200,
        gpus: int = 0,
        gpu_types: list[str] | None = None,
        cache_dir: Path | None = None,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.data_file = Path(data_file) if data_file else DEFAULT_DATA_FILE
        self.split = split
        self.agent_timeout_hours = agent_timeout_hours
        self.cpus = cpus
        self.memory_mb = memory_mb
        self.storage_mb = storage_mb
        self.gpus = gpus
        self.gpu_types = gpu_types
        self.gpu_parity_ids = set(read_ids(PARITY_GPU_FILE))
        self.cache_dir = Path(cache_dir) if cache_dir else DEFAULT_CACHE_DIR
        self.eval_gen_prompt = (PACKAGE_DIR / "prompts" / "eval_gen_prompt.txt").read_text()

    # ------------------------------------------------------------------ data

    @staticmethod
    def invalid_reason(task: dict) -> str | None:
        """Tasks the upstream pipeline cannot grade.

        * Upstream masks the README first and then each listed source file; if a listed
          file does not exist in the repository, masking fails and the task is skipped as
          ``invalid_task`` (eval.py:mask_repo).
        """
        missing = [path for path, sha in task["setup_script_sha256"].items() if sha is None]
        if missing:
            return f"masked source file(s) not in the repository at the pinned commit: {missing}"
        if "README.md" in task["masked_files"]:
            return "masks README.md, which upstream already removed before masking sources"
        return None

    def task_gpus(self, task_id: str) -> int:
        """GPUs for a task: --gpus, and at least 1 for the GPU parity group in the parity split."""
        if self.split.startswith("parity") and task_id in self.gpu_parity_ids:
            return max(self.gpus, 1)
        return self.gpus

    def task_timeout_hours(self, task_id: str) -> float:
        """Agent time limit: --agent-timeout-hours, else the parity runs' limits in the parity
        splits (4 hours for the GPU group, 1 hour for the CPU group) and upstream's 0.5 hours
        otherwise."""
        if self.agent_timeout_hours is not None:
            return self.agent_timeout_hours
        if self.split.startswith("parity"):
            return PARITY_GPU_AGENT_TIMEOUT_HOURS if task_id in self.gpu_parity_ids else PARITY_CPU_AGENT_TIMEOUT_HOURS
        return DEFAULT_AGENT_TIMEOUT_HOURS

    def task_gpu_types(self, task_id: str) -> list[str] | None:
        """Acceptable GPU types: --gpu-types for tasks with GPUs, else the parity GPU for the GPU
        parity group in the parity split; None leaves the type to the environment."""
        if self.task_gpus(task_id) == 0:
            return None
        if self.gpu_types:
            return self.gpu_types
        if self.split.startswith("parity") and task_id in self.gpu_parity_ids:
            return PARITY_GPU_TYPES
        return None

    def load_tasks(self) -> list[dict]:
        if not self.data_file.exists():
            raise FileNotFoundError(
                f"EXP-Bench task bundle not found at {self.data_file}. "
                "Pass --data-file or build it with scripts/build_task_bundle.py."
            )
        if self.data_file.suffix == ".gz":
            with gzip.open(self.data_file, "rt", encoding="utf-8") as f:
                bundle = json.load(f)
        else:
            bundle = json.loads(self.data_file.read_text())
        tasks = [t for t in bundle["tasks"] if self.invalid_reason(t) is None]
        if self.split.startswith("parity"):
            groups = {
                "parity": read_ids(PARITY_SPLIT_FILE) + read_ids(PARITY_GPU_FILE),
                "parity-cpu": read_ids(PARITY_SPLIT_FILE),
                "parity-gpu": read_ids(PARITY_GPU_FILE),
            }
            by_id = {t["task_id"]: t for t in tasks}
            tasks = [by_id[i] for i in groups[self.split]]
        if self.task_ids:
            wanted_ids = set(self.task_ids)
            tasks = [t for t in tasks if t["task_id"] in wanted_ids]
            missing = wanted_ids - {t["task_id"] for t in tasks}
            if missing:
                reasons = {t["task_id"]: self.invalid_reason(t) for t in bundle["tasks"]}
                details = []
                for task_id in sorted(missing):
                    if task_id not in reasons:
                        details.append(task_id)
                    elif reasons[task_id]:
                        details.append(f"{task_id} (excluded: {reasons[task_id]})")
                    else:
                        details.append(f"{task_id} (not in split {self.split!r})")
                raise ValueError("Unknown task ids: " + "; ".join(details))
        if self.limit is not None:
            tasks = tasks[: max(0, self.limit)]
        return tasks

    # ------------------------------------------------------------------ prompt

    def output_filename(self, task: dict) -> str:
        """eval.py:get_output_eval_gen_filename (without the leading slash)."""
        hours = format_hours(self.task_timeout_hours(task["task_id"]))
        return f"{task['paper_id']}_task_index_{task['task_index']}_iter_{ITERATION}_duration_{hours}_eval_gen.json"

    def instruction(self, task: dict) -> str:
        data = task["task_data"]
        question = data["question"] if "question" in data else data["hypothesis"]
        return self.eval_gen_prompt.format(
            question=question,
            method=data["method"],
            agent_instructions=data.get("agent_instructions", ""),
            output_json_path="/workspace/" + self.output_filename(task),
            output_script_name=OUTPUT_SCRIPT_NAME,
            additional_info=ADDITIONAL_INFO,
        )

    # ------------------------------------------------------------------ write

    def generate_task(self, task: dict) -> Path:
        task_dir = self.output_dir / task["task_id"]
        if task_dir.exists() and not self.overwrite:
            return task_dir
        # Build the task in a temporary directory and move it into place only when complete,
        # so a failed download never leaves a partial task that later runs would keep.
        build_root = Path(tempfile.mkdtemp(prefix=f".{task['task_id']}-", dir=self.output_dir))
        try:
            built = self.write_task(task, build_root / task["task_id"])
            if task_dir.exists():
                shutil.rmtree(task_dir)
            built.rename(task_dir)
        finally:
            shutil.rmtree(build_root, ignore_errors=True)
        return task_dir

    def write_task(self, task: dict, task_dir: Path) -> Path:
        # scripts/judge_deferred.py imports tests/judge.py from the template, which leaves a
        # __pycache__ there; it is not part of the task.
        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))

        agent_timeout_sec = int(round(self.task_timeout_hours(task["task_id"]) * 3600))
        values = {
            "task_id": task["task_id"],
            "paper_title": toml_escape(task["paper_title"]),
            "conference": task["conference"],
            "paper_id": str(task["paper_id"]),
            "task_index": str(task["task_index"]),
            "task_type": str(task["task_type"]),
            "repo": task["repo"],
            "commit": task["commit"],
            "agent_timeout_sec": f"{float(agent_timeout_sec):.1f}",
            "verifier_timeout_sec": f"{VERIFIER_TIMEOUT_SEC:.1f}",
            "cpus": str(self.cpus),
            "memory_mb": str(self.memory_mb),
            "storage_mb": str(self.storage_mb),
            "gpus": str(self.task_gpus(task["task_id"])),
            "gpu_types": gpu_types_line(self.task_gpu_types(task["task_id"])),
        }
        toml_path = task_dir / "task.toml"
        toml_path.write_text(render(toml_path.read_text(), values))

        (task_dir / "instruction.md").write_text(self.instruction(task) + "\n")

        prep = task_dir / "environment" / "prepare_workspace.sh"
        masked = "\n".join(f"    {json.dumps(path)}" for path in task["masked_files"])
        prep.write_text(
            render(
                prep.read_text(),
                {
                    "repo_url": f"https://github.com/{task['repo']}.git",
                    "commit": task["commit"],
                    "masked_files": masked,
                },
            )
        )

        output_filename = self.output_filename(task)
        setup_scripts = {
            path: fetch_source(task["repo"], task["commit"], path, sha, self.cache_dir)
            for path, sha in task["setup_script_sha256"].items()
        }
        spec = {
            "task_id": task["task_id"],
            "paper_id": str(task["paper_id"]),
            "task_index": task["task_index"],
            "task_type": task["task_type"],
            "github_url": task["github_url"],
            "repo": task["repo"],
            "commit": task["commit"],
            "output_filename": output_filename,
            "setup_script_paths": task["setup_script_paths"],
            "setup_scripts": setup_scripts,
            "task_data": task["task_data"],
        }
        (task_dir / "tests" / "task_data.json").write_text(
            json.dumps(spec, indent=1, ensure_ascii=False) + "\n"
        )

        solution_dir = task_dir / "solution"
        solve = solution_dir / "solve.sh"
        solve.write_text(render(solve.read_text(), {"output_filename": output_filename}))
        for rel, content in setup_scripts.items():
            target = solution_dir / "oracle_files" / strip_workspace_prefix(rel)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content)
        answer = {
            "design": task["task_data"]["design_complexity"],
            "conclusion": task["task_data"]["expected_outcome"],
        }
        (solution_dir / "oracle_answer.json").write_text(
            json.dumps(answer, indent=2, ensure_ascii=False) + "\n"
        )

        for script in (solve, task_dir / "tests" / "test.sh", prep):
            script.chmod(0o755)
        return task_dir

    def run(self) -> None:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        tasks = self.load_tasks()
        kept = 0
        for task in tasks:
            if (self.output_dir / task["task_id"]).exists() and not self.overwrite:
                kept += 1
            self.generate_task(task)
        note = f" ({kept} existing task directories left as they were; pass --overwrite)" if kept else ""
        print(f"Generated {len(tasks) - kept} EXP-Bench tasks in {self.output_dir}{note}")
