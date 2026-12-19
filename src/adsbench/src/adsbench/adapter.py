"""Convert Parallel AI's frozen AdsBench v1.3 test split to offline Harbor tasks."""

import hashlib
import shutil
import tempfile
from pathlib import Path
from string import Template
from urllib.request import urlopen

import simplejson as json

REVISION = "8f932be1c5824300170811299b5b64df7c0cdba3"
BASE_URL = f"https://raw.githubusercontent.com/parallel-ai-inc/google-ads-ai-agent-benchmark/{REVISION}"
TASKS = "tasks-v1.3/benchmark-v1.3.json"
GOLD = "answers/gold-v1.3.json"
GRADER = "environments/adsbench/adsbench/grader.py"
SHA256 = {
    TASKS: "703c7e23752eabbc0f0807dab9f295e796785fb1101aa19fb21fd3e02dcaa49d",
    GOLD: "f13fcc4bc341c119e026a348694d79d6c262d8941641708363c0b0f922762298",
    GRADER: "69e6effe6528bafe0c530d2975fe86616f7ac1d9bf51ad1776f54131a3a94648",
}
TEMPLATE = Path(__file__).parent / "task-template"


def read_source(filename: str, source_dir: Path | None) -> bytes:
    if source_dir is None:
        with urlopen(f"{BASE_URL}/{filename}", timeout=60) as response:
            data = response.read()
    else:
        data = (source_dir / filename).read_bytes()
    if hashlib.sha256(data).hexdigest() != SHA256[filename]:
        raise ValueError(
            f"SHA-256 mismatch for {filename}. Expected revision {REVISION}."
        )
    return data


def workspace_prompt(task: dict) -> str:
    """Reproduce taskset.py's workspace_files mode (Parallel AI, MIT)."""
    files = task["files"]
    file_list = ", ".join(f"`inputs/{name}`" for name in sorted(files))
    prefix = (
        f"WORKSPACE: The task input file(s) are saved in your current working directory under: {file_list}.\n"
        "You have Python 3 and file tools available in this isolated workspace. Use Python 3 to parse the files and verify every calculation. "
        "Stay strictly inside your current working directory (do not access parent or external directories, and do not access the web).\n"
        "When finished, return ONLY the single requested JSON object as your final response (no markdown fences, no extra prose, no extra keys).\n\n"
    )
    prompt = task["prompt"]
    for name, content in files.items():
        language = Path(name).suffix[1:]
        block = f"File `{name}`:\n```{language}\n{content}\n```"
        if block not in prompt:
            raise ValueError(f"{task['id']}: missing inline file block for {name}")
        prompt = prompt.replace(
            block, f"File `inputs/{name}` (staged in workspace; read from disk).", 1
        )
    return prefix + prompt


def render_task(directory: Path, task: dict, answer: dict, grader: bytes) -> None:
    shutil.copytree(
        TEMPLATE, directory, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
    )
    config = directory / "task.toml"
    config.write_text(
        Template(config.read_text()).substitute(task, task_id=directory.name)
    )
    instruction = directory / "instruction.md"
    instruction.write_text(
        instruction.read_text().format(prompt=workspace_prompt(task)), encoding="utf-8"
    )

    inputs = directory / "environment" / "inputs"
    inputs.mkdir()
    for name, content in task["files"].items():
        if not name or Path(name).name != name or name == "..":
            raise ValueError(f"Unsafe input filename: {name!r}")
        data = content.encode("utf-8")
        if hashlib.sha256(data).hexdigest() != task["file_hashes"][name]:
            raise ValueError(f"{task['id']}: SHA-256 mismatch for {name}")
        (inputs / name).write_bytes(data)

    # Keep the per-task key and the grader out of the image build context.
    case = {
        "task": {key: task[key] for key in ("id", "track", "category")},
        "gold": {
            key: answer[key]
            for key in ("category", "expected", "output_schema", "trap_signatures")
        },
    }
    (directory / "tests" / "grader.py").write_bytes(grader)
    (directory / "tests" / "case.json").write_text(
        json.dumps(case, use_decimal=True) + "\n"
    )
    (directory / "solution" / "answer.json").write_text(
        json.dumps(answer["expected"], use_decimal=True) + "\n"
    )
    for script in ("solution/solve.sh", "tests/test.sh"):
        (directory / script).chmod(0o755)


class AdsBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        *,
        source_dir: Path | None = None,
        task_ids: list[str] | None = None,
        limit: int | None = None,
        overwrite: bool = False,
    ):
        self.output_dir = output_dir
        self.source_dir = source_dir
        self.task_ids = task_ids
        self.limit = limit
        self.overwrite = overwrite

    def run(self) -> tuple[int, int]:
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be positive")
        bundle = json.loads(read_source(TASKS, self.source_dir))
        # Preserve every decimal through both the case file and oracle JSON.
        gold = json.loads(read_source(GOLD, self.source_dir), use_decimal=True)
        if gold["tasks_bundle_sha256"] != SHA256[TASKS]:
            raise ValueError("The answer key does not match the test split")
        tasks = {f"adsbench-{task['id'].lower()}": task for task in bundle["tasks"]}
        selected = list(tasks)
        if self.task_ids is not None:
            unknown = set(self.task_ids) - tasks.keys()
            if unknown:
                raise ValueError(f"Unknown task IDs: {', '.join(sorted(unknown))}")
            selected = [name for name in selected if name in self.task_ids]
        selected = selected[: self.limit]

        grader = read_source(GRADER, self.source_dir)
        self.output_dir.mkdir(parents=True, exist_ok=True)
        generated = 0
        for name in selected:
            target = self.output_dir / name
            if target.is_symlink() or (target.exists() and not target.is_dir()):
                raise ValueError(f"Expected a task directory at {target}")
            if target.exists() and not self.overwrite:
                continue
            if target.exists() and not (target / "task.toml").is_file():
                raise ValueError(f"Refusing to replace a non-task directory: {target}")
            task = tasks[name]
            with tempfile.TemporaryDirectory(dir=self.output_dir) as temp:
                staged = Path(temp) / name
                render_task(staged, task, gold["answers"][task["id"]], grader)
                if target.exists():
                    target.rename(Path(temp) / "previous")
                staged.rename(target)
            generated += 1
        return generated, len(selected) - generated
