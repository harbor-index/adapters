import functools
import importlib
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from types import ModuleType

REPO_URL = "https://github.com/HaCTang/ReactionMechanismReasoning"
COMMIT = "3a09d358d59e788b9364e4832803069626c517f9"
ENV_VAR = "FUKUYAMABENCH_UPSTREAM_DIR"

SYSTEM_PROMPT_KEY = "pathway_student_system_prompt"
USER_TEMPLATE_KEY = "pathway_student_template_prompt"

# Paths the adapter reads. A checkout whose copies differ from the pinned commit is rejected.
PINNED_PATHS = ("eval", "fukuyama_bench/mechanisms", "LICENSE")
# The scorer files copied into every generated task.
SCORER_FILES = ("eval/eval_infer_pathway.py", "eval/matching.py")


@dataclass(frozen=True)
class Upstream:
    root: Path
    runner: ModuleType
    evaluator: ModuleType
    system_prompt: str
    user_template: str

    @property
    def mechanisms_dir(self) -> Path:
        return self.root / "fukuyama_bench" / "mechanisms"


def default_dir() -> Path:
    override = os.environ.get(ENV_VAR)
    if override:
        return Path(override)
    return Path.home() / ".cache" / "harbor-fukuyamabench" / COMMIT


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def checkout(path: Path | None = None) -> Path:
    """Return a checkout of the original repository at the pinned commit, cloning it if absent."""
    root = Path(path) if path else default_dir()
    if not (root / ".git").exists():
        root.parent.mkdir(parents=True, exist_ok=True)
        subprocess.run(["git", "clone", "--quiet", REPO_URL, str(root)], check=True)
        _git(root, "checkout", "--quiet", COMMIT)
    head = _git(root, "rev-parse", "HEAD")
    if head != COMMIT:
        raise RuntimeError(f"{root} is at {head}, expected the pinned commit {COMMIT}")
    changed = _git(root, "status", "--porcelain", "--", *PINNED_PATHS)
    if changed:
        raise RuntimeError(f"{root} differs from the pinned commit:\n{changed}")
    return root


@functools.cache
def _load(root: Path) -> Upstream:
    # The original's evaluator imports its sibling module by bare name, so its folder goes on the path.
    eval_dir = str(root / "eval")
    if eval_dir not in sys.path:
        sys.path.insert(0, eval_dir)
    runner = importlib.import_module("run_infer_pathway")
    evaluator = importlib.import_module("eval_infer_pathway")
    prompts = runner.load_prompts(
        str(root / "eval" / "prompts" / "infer_pathway_prompts.yaml")
    )
    return Upstream(
        root=root,
        runner=runner,
        evaluator=evaluator,
        system_prompt=prompts[SYSTEM_PROMPT_KEY],
        user_template=prompts[USER_TEMPLATE_KEY],
    )


def load(path: Path | str | None = None) -> Upstream:
    return _load(checkout(Path(path) if path else None).resolve())
