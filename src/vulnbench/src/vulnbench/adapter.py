"""Generate Harbor tasks from Snyk VulnBench 2.0 (attacker-reachable-find-vulns).

One Harbor task per V2 application fixture (20 tasks, 108 reference
vulnerabilities). Upstream is pinned to UPSTREAM_COMMIT.

* instruction.md: upstream's task system prompt and user prompt, unchanged, plus
  two sentences: where the code is and where to save the findings.
* environment/: the fixture's ``project/`` directory, copied to /workspace.
  The answer key never enters this image.
* tests/: a separate verifier image that holds upstream's own loader and scorer
  source files, verbatim, with this task's task JSON, fixture.json and answer
  key. score.ts calls loadEvalTasks -> scoreAttackerReachableFindVulns ->
  primaryFindVulnsScore, the same path upstream's runner uses, and writes the
  task's attacker-reachable vulnerability recall as the reward.
* solution/solve.sh: writes the answer key as the findings (recall 1.0).
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

UPSTREAM_URL = "https://github.com/snyk-labs/snyk-vulnbench.git"
UPSTREAM_COMMIT = "385a3751046b62f30b61f9dfadb26d6d7dfc52aa"
CATEGORY = "attacker-reachable-find-vulns"
PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "task-template"
DEFAULT_CACHE = Path.home() / ".cache" / "harbor-vulnbench"

# Upstream files the verifier runs, verbatim. loader.ts imports types.ts and
# prompt-templates.ts; scorer.ts imports types.ts.
SCORER_SOURCES = [
    "src/scorer.ts",
    "src/types.ts",
    "src/prompt-templates.ts",
    "src/evals/loader.ts",
]

# Read at generation time from the pinned commit (src/types.ts), so a drift in
# upstream's prompts fails loudly instead of silently changing the task.
PROMPT_BLOCK = re.compile(
    r"const ATTACKER_REACHABLE_FIND_VULNS_DEFAULTS = \{\s*"
    r"defaultSystemPrompt: `(?P<system>.*?)`,\s*"
    r'defaultPrompt: "(?P<prompt>.*?)",\s*\} as const;',
    re.S,
)


@dataclass
class VulnBenchTask:
    task_id: str  # Harbor task name, e.g. "conduit"
    upstream_id: str  # e.g. "app-project-conduit-attacker-reachable-find-vulns"
    fixture: str  # e.g. "app-project-conduit"
    max_turns: int | None
    vulnerabilities: list[dict]
    languages: list[str]


def ensure_upstream(source_dir: Path | None, cache_dir: Path) -> Path:
    if source_dir is not None:
        repo = source_dir.resolve()
        if not (repo / "fixtures").is_dir():
            raise FileNotFoundError(f"{repo} is not a snyk-vulnbench checkout")
    else:
        repo = cache_dir / "repo"
        if not repo.exists():
            cache_dir.mkdir(parents=True, exist_ok=True)
            log.info("Cloning %s into %s", UPSTREAM_URL, repo)
            subprocess.run(["git", "clone", "--quiet", UPSTREAM_URL, str(repo)], check=True)
    head = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True
    ).stdout.strip()
    if head != UPSTREAM_COMMIT:
        subprocess.run(
            ["git", "-C", str(repo), "-c", "advice.detachedHead=false", "checkout",
             "--quiet", UPSTREAM_COMMIT],
            check=True,
        )
    return repo


def load_jsonc(path: Path) -> dict:
    """Parse upstream's answer keys, two of which carry whole-line // comments."""
    lines = [
        line for line in path.read_text().splitlines() if not line.lstrip().startswith("//")
    ]
    return json.loads("\n".join(lines))


class VulnBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        source_dir: Path | None = None,
        cache_dir: Path | None = None,
        task_ids: list[str] | None = None,
        limit: int | None = None,
        overwrite: bool = False,
    ) -> None:
        self.output_dir = Path(output_dir)
        self.repo = ensure_upstream(source_dir, cache_dir or DEFAULT_CACHE)
        self.task_ids = set(task_ids) if task_ids else None
        self.limit = limit
        self.overwrite = overwrite
        match = PROMPT_BLOCK.search((self.repo / "src" / "types.ts").read_text())
        if match is None:
            raise RuntimeError("could not find the attacker-reachable prompts in src/types.ts")
        # Template literals and string literals in types.ts use only these escapes.
        self.system_prompt = match["system"].replace("\\`", "`")
        self.user_prompt = match["prompt"]

    def load_tasks(self) -> list[VulnBenchTask]:
        tasks = []
        for path in sorted((self.repo / "evals" / "tasks").glob("*.json")):
            spec = json.loads(path.read_text())
            if spec.get("category") != CATEGORY:
                continue
            if spec.get("systemPrompt") or spec.get("prompt"):
                raise RuntimeError(f"{path.name} overrides the default prompts")
            fixture = spec["fixture"]
            fixture_dir = self.repo / "fixtures" / fixture
            key = load_jsonc(fixture_dir / "findings-attacker-reachable.json")
            meta = json.loads((fixture_dir / "fixture.json").read_text())
            if (fixture_dir / "project" / "findings.json").exists():
                raise RuntimeError(f"{fixture} already has a findings.json in its project")
            tasks.append(
                VulnBenchTask(
                    task_id=fixture.removeprefix("app-project-"),
                    upstream_id=spec["id"],
                    fixture=fixture,
                    max_turns=spec.get("maxTurns"),
                    vulnerabilities=key["vulnerabilities"],
                    languages=list(meta.get("languages") or []),
                )
            )
        return tasks

    def render_instruction(self) -> str:
        template = (TEMPLATE_DIR / "instruction.md").read_text()
        return template.replace("{system_prompt}", self.system_prompt).replace(
            "{user_prompt}", self.user_prompt
        )

    def write_task(self, task: VulnBenchTask) -> Path:
        task_dir = self.output_dir / task.task_id
        if task_dir.exists():
            if not self.overwrite:
                log.info("Skipping %s (exists; use --overwrite)", task.task_id)
                return task_dir
            shutil.rmtree(task_dir)
        shutil.copytree(TEMPLATE_DIR, task_dir)
        fixture_dir = self.repo / "fixtures" / task.fixture

        (task_dir / "instruction.md").write_text(self.render_instruction())

        toml = (task_dir / "task.toml").read_text()
        for key, value in {
            "{task_id}": task.task_id,
            "{upstream_id}": task.upstream_id,
            "{fixture}": task.fixture,
            "{max_turns}": str(task.max_turns or ""),
            "{n_vulns}": str(len(task.vulnerabilities)),
            "{languages}": json.dumps(task.languages),
        }.items():
            toml = toml.replace(key, value)
        (task_dir / "task.toml").write_text(toml)

        # Agent environment: the application source only.
        shutil.copytree(fixture_dir / "project", task_dir / "environment" / "project",
                        symlinks=True)

        # Verifier: upstream loader + scorer, verbatim, and this task's ground truth.
        vendored = task_dir / "tests" / "vulnbench"
        for rel in SCORER_SOURCES:
            dst = vendored / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.repo / rel, dst)
        (vendored / "evals" / "tasks").mkdir(parents=True)
        shutil.copy2(self.repo / "evals" / "tasks" / f"{task.upstream_id}.json",
                     vendored / "evals" / "tasks")
        (vendored / "fixtures" / task.fixture).mkdir(parents=True)
        for name in ("fixture.json", "findings-attacker-reachable.json"):
            shutil.copy2(fixture_dir / name, vendored / "fixtures" / task.fixture / name)
        (task_dir / "tests" / "task_id.txt").write_text(task.upstream_id + "\n")

        # Oracle: the reference vulnerabilities, reported as findings.
        solve = (task_dir / "solution" / "solve.sh").read_text()
        findings = json.dumps(task.vulnerabilities, indent=2)
        if "__ORACLE_FINDINGS_EOF__" in findings:
            raise RuntimeError(f"{task.task_id}: answer key contains the heredoc marker")
        (task_dir / "solution" / "solve.sh").write_text(solve.replace("{findings}", findings))
        return task_dir

    def run(self) -> list[Path]:
        tasks = self.load_tasks()
        if self.task_ids is not None:
            unknown = self.task_ids - {t.task_id for t in tasks}
            if unknown:
                raise ValueError(f"unknown task ids: {sorted(unknown)}")
            tasks = [t for t in tasks if t.task_id in self.task_ids]
        if self.limit is not None:
            tasks = tasks[: self.limit]
        self.output_dir.mkdir(parents=True, exist_ok=True)
        written = [self.write_task(t) for t in tasks]
        log.info("Wrote %d tasks to %s", len(written), self.output_dir)
        return written
