import ast
import os
import subprocess
import tomllib
from dataclasses import dataclass
from pathlib import Path

REPO_URL = "https://github.com/Thinking-Space/AutoRLBench"
COMMIT = "82a315f7a595fd3e74697bfb0bd83d876ac84239"
ENV_VAR = "AUTORLBENCH_UPSTREAM_DIR"

# Paths the adapter reads. A checkout whose copies differ from the pinned commit is rejected.
PINNED_PATHS = ("tasks", "autorlbench", "LICENSE")
# The website and its agent traces make up half of the repository and are not needed.
SPARSE_PATTERNS = "/*\n!/page/\n!/assets/\n"

GRADER_DIR = "autorlbench/issue_eval"
ISOLATION_FILES = (
    "autorlbench/tasks/runtime_inputs.py",
    "autorlbench/runtimes/agent_isolation.py",
)
RUNTIME_CONSTANTS = "autorlbench/runtimes/base.py"


@dataclass(frozen=True)
class UpstreamTask:
    root: Path
    author: str
    image: str
    env: dict[str, str]

    @property
    def name(self) -> str:
        return self.root.name

    @property
    def issue_dir(self) -> Path:
        return self.root / "evaluations" / "issue"


@dataclass(frozen=True)
class Upstream:
    root: Path
    tasks: dict[str, UpstreamTask]
    activate_body: str
    offline_env: dict[str, str]


def default_dir() -> Path:
    override = os.environ.get(ENV_VAR)
    if override:
        return Path(override)
    return Path.home() / ".cache" / "harbor-autorlbench" / COMMIT


def _git(root: Path, *args: str) -> str:
    result = subprocess.run(
        ["git", "-C", str(root), *args], check=True, capture_output=True, text=True
    )
    return result.stdout.strip()


def _clone(root: Path) -> None:
    root.mkdir(parents=True, exist_ok=True)
    _git(root, "init", "--quiet")
    _git(root, "remote", "add", "origin", REPO_URL)
    _git(root, "config", "core.sparseCheckout", "true")
    # Git before 2.27 accepts fetch --filter only in a repository already marked as a partial clone.
    _git(root, "config", "core.repositoryFormatVersion", "1")
    _git(root, "config", "extensions.partialClone", "origin")
    (root / ".git" / "info" / "sparse-checkout").write_text(SPARSE_PATTERNS)
    _git(root, "fetch", "--quiet", "--depth=1", "--filter=blob:none", "origin", COMMIT)
    _git(root, "checkout", "--quiet", COMMIT)


def checkout(path: Path | None = None) -> Path:
    """Return a checkout of the original repository at the pinned commit, cloning it if absent."""
    root = Path(path) if path else default_dir()
    if not (root / ".git").exists():
        _clone(root)
    head = _git(root, "rev-parse", "HEAD")
    if head != COMMIT:
        raise RuntimeError(f"{root} is at {head}, expected the pinned commit {COMMIT}")
    changed = _git(root, "status", "--porcelain", "--", *PINNED_PATHS)
    if changed:
        raise RuntimeError(f"{root} differs from the pinned commit:\n{changed}")
    return root


def _runtime_constants(root: Path) -> dict[str, object]:
    """Literal constants of the original runtime module.

    They are read from the source because the original package has the same import name as this one.
    """
    tree = ast.parse((root / RUNTIME_CONSTANTS).read_text(encoding="utf-8"))
    wanted = {"AUTORLBENCH_ACTIVATE_BODY", "OFFLINE_ENV"}
    found = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in wanted:
                found[name] = ast.literal_eval(node.value)
    if found.keys() != wanted:
        raise RuntimeError(f"{RUNTIME_CONSTANTS} lacks {sorted(wanted - found.keys())}")
    return found


def _load_task(root: Path) -> UpstreamTask:
    config = tomllib.loads((root / "task.toml").read_text(encoding="utf-8"))
    environment = config["environment"]
    return UpstreamTask(
        root=root,
        author=config["submitter"]["name"],
        image=environment["image"],
        env={key: str(value) for key, value in environment.get("env", {}).items()},
    )


def load(path: Path | None = None) -> Upstream:
    root = checkout(path).resolve()
    tasks = [_load_task(p.parent) for p in sorted(root.glob("tasks/*/*/task.toml"))]
    constants = _runtime_constants(root)
    return Upstream(
        root=root,
        tasks={task.name: task for task in tasks},
        activate_body=constants["AUTORLBENCH_ACTIVATE_BODY"],
        offline_env=constants["OFFLINE_ENV"],
    )
