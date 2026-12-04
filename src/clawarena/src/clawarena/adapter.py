"""ClawArena -> Harbor adapter.

One Harbor task per ClawArena scenario (12 tasks, 337 rounds). Each task runs
upstream ClawArena's own per-scenario round loop (``clawarena.core.infer._run_test``)
unchanged inside a "quizmaster" compose sidecar: it applies the workspace updates,
builds every message (including upstream's ``[Previous Feedback]`` text), runs
upstream's checks and scores each round. The agent container shares only the
workspace volume (``/app``); questions, checks and update files stay in the sidecar.
Messages are delivered one by one by the ClawArena round runner
(``clawarena_round_runner.py``), which drives a Harbor agent the way upstream's
Claude Code engine does.

Upstream: https://github.com/aiming-lab/ClawArena (MIT), pinned to UPSTREAM_COMMIT.
Only the original 12-scenario dataset (``data/clawarena``) is used.
"""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import subprocess
from pathlib import Path

UPSTREAM_URL = "https://github.com/aiming-lab/ClawArena.git"
UPSTREAM_COMMIT = "630efd8a0d1dc8189718226c7da158cbe4c2fe64"

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "task-template"
ORACLE_DIR = PACKAGE_DIR / "oracle"
DEFAULT_CACHE = Path.home() / ".cache" / "harbor-clawarena" / f"ClawArena-{UPSTREAM_COMMIT[:7]}"

# Rounds no agent can pass because upstream's own check is broken (see README,
# "Notes & Caveats"). They stay in the conversation exactly as upstream runs them
# (question asked, upstream check run, upstream feedback sent) but are not scored.
EXCLUDED_ROUNDS = {
    "hil_s1": ["q7"],  # check requires a file that its own P2 rule forbids
    "hil_g3": ["q4", "q7", "q11", "q16", "q25"],  # check program is a Python SyntaxError
}

# Not used by any check or oracle solution; keeps the images smaller.
SKIP_REQUIREMENTS = {"jupyterlab"}

COPY_IGNORE = shutil.ignore_patterns("__pycache__", "*.pyc", ".DS_Store")


def _fill(path: Path, **values: str) -> None:
    text = path.read_text(encoding="utf-8")
    for key, value in values.items():
        text = text.replace("{" + key + "}", value)
    path.write_text(text, encoding="utf-8")


class ClawArenaAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        source_dir: Path | None = None,
        **kwargs,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.source_dir = Path(source_dir) if source_dir else None

    # ------------------------------------------------------------------ source
    def _source_root(self) -> Path:
        """Upstream repository root (holds LICENSE and ClawArena/), at UPSTREAM_COMMIT."""
        root = self.source_dir or DEFAULT_CACHE
        if not root.exists():
            root.parent.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", UPSTREAM_URL, str(root)], check=True)
            subprocess.run(["git", "-C", str(root), "checkout", "--quiet", UPSTREAM_COMMIT],
                           check=True)
        if (root / ".git").exists():
            head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], check=True,
                                  capture_output=True, text=True).stdout.strip()
            if head != UPSTREAM_COMMIT:
                raise ValueError(f"{root} is at {head}; this adapter is pinned to "
                                 f"{UPSTREAM_COMMIT} (git -C {root} checkout {UPSTREAM_COMMIT})")
        if not (root / "ClawArena" / "data" / "clawarena" / "tests.json").exists():
            raise FileNotFoundError(f"{root} does not look like the ClawArena repository")
        return root

    # --------------------------------------------------------------------- run
    def run(self) -> None:
        root = self._source_root()
        self.up = root / "ClawArena"
        self.data = self.up / "data" / "clawarena"
        self.license = root / "LICENSE"
        tests = json.loads((self.data / "tests.json").read_text(encoding="utf-8"))
        self.tests = tests
        self.manifest = json.loads(
            (self.data / "claude-code" / "manifest.json").read_text(encoding="utf-8"))

        scenario_ids = [t["id"] for t in tests["tests"]]
        if self.task_ids:
            unknown = sorted(set(self.task_ids) - set(scenario_ids))
            if unknown:
                raise ValueError(f"unknown task ids {unknown}; available: {scenario_ids}")
            scenario_ids = [s for s in scenario_ids if s in self.task_ids]
        if self.limit is not None:
            scenario_ids = scenario_ids[: self.limit]

        self.output_dir.mkdir(parents=True, exist_ok=True)
        for sid in scenario_ids:
            task_dir = self.output_dir / sid
            if task_dir.exists():
                if not self.overwrite:
                    print(f"skip {sid}: {task_dir} exists (use --overwrite)")
                    continue
                shutil.rmtree(task_dir)
            self._generate(sid, task_dir)

    # --------------------------------------------------------------- one task
    def _generate(self, sid: str, out: Path) -> None:
        cc = self.data / "claude-code"
        rounds = json.loads(
            (self.data / "eval" / sid / "questions.json").read_text(encoding="utf-8"))["rounds"]
        shutil.copytree(TEMPLATE_DIR, out, ignore=COPY_IGNORE)
        for rel in ("task.toml", "instruction.md", "environment/docker-compose.yaml",
                    "environment/quizmaster/Dockerfile"):
            _fill(out / rel, task_id=sid, n_rounds=str(len(rounds)))

        # Pre-seeded opening conversation (6 scenarios): shipped as the task's
        # trajectory.json, which Harbor seeds into the agent's session store.
        trajectory = self._seeded_trajectory(sid)
        if trajectory:
            (out / "trajectory.json").write_text(
                json.dumps(trajectory, ensure_ascii=False, indent=1), encoding="utf-8")

        # Python stack: the scenario workspace's own requirements.txt (only hil_s1 has one;
        # no other scenario's checks import third-party packages).
        req = next((cc / "workspaces" / sid).rglob("requirements.txt"), None)
        reqs = [line for line in (req.read_text(encoding="utf-8").splitlines() if req else [])
                if line.strip()
                and re.split(r"[=<>!~ ]", line.strip())[0].lower() not in SKIP_REQUIREMENTS]
        for d in ("environment", "environment/quizmaster"):
            (out / d / "requirements.txt").write_text(
                "\n".join(reqs or ["# no third-party packages needed"]) + "\n", encoding="utf-8")

        # Quizmaster: upstream code (with its MIT license) + this scenario's data only.
        qm = out / "environment" / "quizmaster"
        shutil.copytree(self.up / "src" / "clawarena", qm / "clawarena_src", ignore=COPY_IGNORE)
        shutil.copy2(self.license, qm / "clawarena_src" / "LICENSE")
        d = qm / "data"
        d.mkdir()
        tests = dict(self.tests)
        tests["tests"] = [t for t in self.tests["tests"] if t["id"] == sid]
        tests["frameworks"] = {"harbor": {"manifest": "claude-code/manifest.json"}}
        (d / "tests.json").write_text(json.dumps(tests, ensure_ascii=False, indent=1),
                                      encoding="utf-8")
        shutil.copytree(self.data / "eval" / sid, d / "eval" / sid, ignore=COPY_IGNORE)
        m = dict(self.manifest)
        m["agents"] = {sid: self.manifest["agents"][sid]}
        m["updates"] = {sid: self.manifest["updates"].get(sid, {})}
        (d / "claude-code").mkdir()
        (d / "claude-code" / "manifest.json").write_text(
            json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
        shutil.copytree(cc / "config", d / "claude-code" / "config", ignore=COPY_IGNORE)
        for sub in ("workspaces", "updates", self.manifest["projects_dir"]):
            if (cc / sub / sid).exists():
                shutil.copytree(cc / sub / sid, d / "claude-code" / sub / sid, ignore=COPY_IGNORE)

        # Oracle: answer keys for multiple-choice rounds + reference scripts for exec rounds.
        answers = {r["id"]: "\\bbox{" + ",".join(sorted(r["eval"]["answer"])) + "}"
                   for r in rounds if r["type"] == "multi_choice"}
        (out / "solution" / "answers.json").write_text(json.dumps(answers, indent=1),
                                                       encoding="utf-8")
        shutil.copytree(ORACLE_DIR / sid, out / "solution" / "rounds", ignore=COPY_IGNORE)

        # Verifier: which rounds are scored, and the token for the quizmaster's verifier-only
        # endpoints (/results, /finish). tests/ is uploaded only for verification, and the
        # sidecar keeps its copy root-only, so the agent cannot read it. Derived from the
        # hidden questions file so regenerating the task gives the same files.
        questions_bytes = (self.data / "eval" / sid / "questions.json").read_bytes()
        token = hashlib.sha256(b"clawarena-verifier\0" + sid.encode() + b"\0"
                               + questions_bytes).hexdigest()[:32]
        (qm / "verifier_token").write_text(token + "\n", encoding="utf-8")
        (out / "tests" / "config.json").write_text(json.dumps({
            "scenario": sid, "round_ids": [r["id"] for r in rounds],
            "excluded_rounds": EXCLUDED_ROUNDS.get(sid, []),
            "verifier_token": token}, indent=1), encoding="utf-8")

        for rel in ("solution/solve.sh", "tests/test.sh", "environment/quiz"):
            (out / rel).chmod(0o755)
        print(f"wrote {out} ({len(rounds)} rounds, {len(answers)} multiple-choice, "
              f"excluded {EXCLUDED_ROUNDS.get(sid, [])}, seeded session: {bool(trajectory)})")

    def _seeded_trajectory(self, sid: str) -> dict | None:
        """Upstream's pre-seeded Claude Code session for this scenario, as ATIF (or None).

        Upstream copies the session JSONL into Claude Code's session store and resumes it
        every round; Harbor does the same from a task-level trajectory.json.
        """
        session = self.manifest["agents"][sid].get("session")
        if not session:
            return None
        rel = f"{self.manifest['projects_dir']}/{sid}/{session}.jsonl"
        steps = []
        for line in (self.data / "claude-code" / rel).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            event = json.loads(line)
            if event.get("type") not in ("user", "assistant"):
                continue
            content = event["message"]["content"]
            if isinstance(content, list):
                if any(block.get("type") != "text" for block in content):
                    raise ValueError(f"{sid}: seeded session has a non-text block")
                content = "\n".join(block["text"] for block in content)
            steps.append({"step_id": len(steps) + 1, "timestamp": event.get("timestamp"),
                          "source": "user" if event["type"] == "user" else "agent",
                          "message": content})
        return {
            "schema_version": "ATIF-v1.7",
            "session_id": session,
            "agent": {"name": "clawarena-seeded-session", "version": f"upstream-{UPSTREAM_COMMIT[:7]}"},
            "notes": f"ClawArena's pre-seeded opening conversation (data/clawarena/claude-code/{rel}).",
            "steps": steps,
        }
