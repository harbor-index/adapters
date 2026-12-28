"""Generate tasks from the pinned CMT-Benchmark release without importing its scorer."""

import hashlib
import json
import shlex
import tomllib
from dataclasses import dataclass
from pathlib import Path
from urllib.request import urlopen

TEMPLATE = Path(__file__).with_name("task-template")
DATA_REV = "35e1697c9ae50f7eba63762113aeb6d98964f245"
CODE_REV = "c1141831af337724a4a47f66f2410c525c861b66"
DATA_URL = f"https://huggingface.co/datasets/CMTBenchmark/cmt_benchmark/resolve/{DATA_REV}/cmt_data.jsonl"
RAW = f"https://raw.githubusercontent.com/JamesRoggeveen/cmt_benchmark_data/{CODE_REV}"
# Snapshot path, upstream URL and SHA-256. Only the four grading modules go into tests/.
SOURCES = {
    "cmt.jsonl": (
        DATA_URL,
        "52d029110dc8d315b3af5be3cff7e526f564365f0f8f4ae24dd4c93e539955b4",
    ),
    "evaluate.py": (
        f"{RAW}/scripts/evaluate.py",
        "e4b387fe2cf8039d0a170f5694cfdafd424f994b685357f4bd788d5679915ee9",
    ),
    "cmtbench/evaluator.py": (
        f"{RAW}/src/cmtbench/evaluator.py",
        "5295d421550736d6de3cec048c2ba6b244a16afcd59a44543cc3b0aa868fd675",
    ),
    "cmtbench/parser.py": (
        f"{RAW}/src/cmtbench/parser.py",
        "f7d7d9aa229010ec1097aa52be6a814e6227252172affa3893d7a39eddc0b7b1",
    ),
    "cmtbench/parser_rules.py": (
        f"{RAW}/src/cmtbench/parser_rules.py",
        "856d29a2b2d7784162e1bd966295fa56aa3a9f1e4d4634b2397362dec6e40bbf",
    ),
}
# From src/cmtbench/config/model_config.json at CODE_REV.
SYSTEM_INSTRUCTION = (
    r"Include any solutions within a single $\boxed{}$ LaTeX environment. "
    r"If there are multiple solutions, separate them with a semicolon within the same $\boxed{}$ environment. "
    "A solution should consist of a single expression and you should not define any helper functions or variables. "
    r"Do not include any other text besides the single solution in the $\boxed{}$ environment, "
    "including information about the limits of variables or any Big O notation."
)
SANITY = (1, 4, 9, 16, 37)
TEMPLATE_FILES = (
    "task.toml",
    "instruction.md",
    "solution/solve.sh",
    "environment/Dockerfile",
    "tests/test.sh",
    "tests/Dockerfile",
    "tests/grade.py",
    "tests/worker.py",
    "tests/verifier_init.py",
    "tests/requirements.txt",
)


def load_sources(directory: Path | None) -> dict[str, bytes]:
    files = {}
    for name, (url, expected) in SOURCES.items():
        if directory is None:
            with urlopen(url, timeout=60) as response:
                data = response.read(2 * 1024 * 1024)
        else:
            data = (directory / name).read_bytes()
        if hashlib.sha256(data).hexdigest() != expected:
            raise ValueError(f"SHA-256 mismatch for {name}")
        files[name] = data
    return files


@dataclass(frozen=True)
class Problem:
    index: int
    prompt: str
    type: str
    parameters: str
    functions: str
    solution: str

    @property
    def slug(self) -> str:
        return f"cmt-{self.index:03d}"

    @property
    def name(self) -> str:
        return f"cmt-benchmark/{self.slug}"

    @property
    def reference_path(self) -> str:
        # Published archives zero file times. Unique paths prevent BuildKit
        # from reusing another task's same-sized answer (harbor#3827).
        return f"tests/reference-{self.slug}.json"

    def render(self, template: dict[str, bytes]) -> dict[str, bytes]:
        result = template.copy()
        result["task.toml"] = (
            template["task.toml"]
            .decode()
            .replace("{slug}", self.slug)
            .replace("{index}", str(self.index))
            .replace("{method}", self.type)
            .replace("{source}", DATA_URL)
            .encode()
        )
        result["instruction.md"] = (
            template["instruction.md"]
            .decode()
            .format(system=SYSTEM_INSTRUCTION, prompt=self.prompt)
            .encode()
        )
        result["solution/solve.sh"] = (
            template["solution/solve.sh"]
            .decode()
            .format(solution=shlex.quote(self.solution))
            .encode()
        )
        reference = {
            "index": self.index,
            "type": self.type,
            "parameters": self.parameters,
            "functions": self.functions,
            "solution": self.solution,
        }
        result[self.reference_path] = (
            json.dumps(reference, ensure_ascii=False) + "\n"
        ).encode()
        return result


def problems(source: bytes) -> list[Problem]:
    items = [Problem(**json.loads(line)) for line in source.splitlines()]
    if [item.index for item in items] != list(range(50)):
        raise ValueError("Expected the 50 distinct CMT v2.1.0 rows in source order")
    return items


def check_destination(path: Path, name: str, files: set[str], overwrite: bool) -> None:
    if path.is_symlink():
        raise ValueError(f"Refusing a linked directory: {path}")
    if not path.exists():
        return
    if not overwrite or not path.is_dir():
        raise ValueError(f"Destination exists: {path}")
    found = set()
    for child in path.rglob("*"):
        if child.is_symlink() or (
            not child.is_dir() and (not child.is_file() or child.stat().st_nlink != 1)
        ):
            raise ValueError(f"Unsafe task path: {child}")
        if child.is_file():
            found.add(child.relative_to(path).as_posix())
    if (
        found != files
        or tomllib.loads((path / "task.toml").read_text()).get("task", {}).get("name")
        != name
    ):
        raise ValueError(
            f"Unexpected contents in {path}. Generate into a new directory."
        )


@dataclass
class CMTBenchmarkAdapter:
    output_dir: Path
    source_dir: Path | None = None
    split: str = "full"
    limit: int | None = None
    task_ids: list[str] | None = None
    overwrite: bool = False

    def select(self, items: list[Problem]) -> list[Problem]:
        if self.split == "sanity":
            items = [p for p in items if p.index in SANITY]
        elif self.split not in ("full", "parity"):
            raise ValueError(f"Unknown split {self.split}")
        if self.task_ids is not None:
            aliases = {key: p for p in items for key in (p.name, p.slug, str(p.index))}
            try:
                items = [aliases[key] for key in self.task_ids]
            except KeyError as exc:
                raise ValueError(f"Unknown task in split {self.split}: {exc}") from exc
            if not items or len({p.index for p in items}) != len(items):
                raise ValueError("Expected distinct, nonempty task IDs")
        if self.limit is not None and self.limit < 1:
            raise ValueError("--limit must be positive")
        return items[: self.limit]

    def run(self) -> int:
        inputs = load_sources(self.source_dir)
        selected = self.select(problems(inputs.pop("cmt.jsonl")))
        common = {name: (TEMPLATE / name).read_bytes() for name in TEMPLATE_FILES}
        common.update({f"tests/upstream/{name}": data for name, data in inputs.items()})
        if self.output_dir.is_symlink():
            raise ValueError(f"Refusing a linked output directory: {self.output_dir}")
        for problem in selected:
            check_destination(
                self.output_dir / problem.slug,
                problem.name,
                set(common) | {problem.reference_path},
                self.overwrite,
            )
        for problem in selected:
            for name, data in problem.render(common).items():
                dest = self.output_dir / problem.slug / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
                dest.chmod(0o755 if name.endswith(".sh") else 0o644)
        return len(selected)
