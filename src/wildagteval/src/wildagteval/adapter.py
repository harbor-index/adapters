"""WildAGTEval -> Harbor tasks.

One Harbor task per upstream *target point* of the isolated-complexity,
complexity-injected setting reported in paper Table 3 (turn-level teacher
forcing, `--turn-level-tf`). Upstream scores each target point as one result
file; the file passes iff all of its turns pass (`unified_analyzer.py`).

Target points are found with upstream's selection rules
(`StepByStepLLMEvaluator.find_target_points`, re-implemented here only to list
them; the runtime re-selects the point with upstream's own code). Target points
whose gold answer fails in upstream itself are excluded (see
`excluded_test_points.json`).
"""

from __future__ import annotations

import hashlib
import json
import random
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import yaml

UPSTREAM_REPO = "https://github.com/Demon-JieHao/WildAGTEval.git"
UPSTREAM_COMMIT = "d5f5c156b4a1ce4e0f32481bc1b14b1e0c1e0ea6"
API_DIR = "API_Complexity"
DATA_DIR = f"{API_DIR}/atomic_conversation_units/success_conversations/Combined_transformed"
PAPER50_DIR = f"{API_DIR}/atomic_conversation_units/success_conversations/Combined50_transformed"

# Paper Table 3, complexity-injected columns, as run by upstream's
# scripts/run_isolated_eval.sh (ABLATION_CONFIGS rows with ON):
# setting -> (prompt file, uncertainty config, target-functions config, label)
SETTINGS = {
    "adhoc": ("centralized_prompt.md", "adhoc.yaml", "target_functions_adhoc.yaml", "ad-hoc rules"),
    "unclear": ("centralized_prompt_unclear.md", "adhoc.yaml", "target_functions_unclear.yaml", "unclear function docs"),
    "info_notice": (
        "centralized_prompt_unclear.md",
        "informational_notice.yaml",
        "target_functions_informational_notice.yaml",
        "informational notices",
    ),
    "irrelevant": (
        "centralized_prompt_unclear.md",
        "partially_irrelevant.yaml",
        "target_functions_partially_irrelevant.yaml",
        "irrelevant information",
    ),
}

DATASET = "wildagteval"
TEMPLATE_DIR = Path(__file__).parent / "task-template"
EXCLUDED_FILE = Path(__file__).parent / "excluded_test_points.json"
# Parity subset: ~5% of the dataset, drawn from the paper's 50-conversation
# evaluation subset, proportional to each setting's share of the full dataset.
PARITY_FRACTION = 0.05
PARITY_SEED = 0


def _slug(s: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", s.lower())).strip("-")


@dataclass(frozen=True)
class TestPoint:
    setting: str
    conversation: str  # file stem, e.g. Conv_user1_DailyInvestmentMonitor_scenario4
    turn: int
    step: int
    function: str

    @property
    def target(self) -> str:
        return f"Turn{self.turn}_Step{self.step}_{self.function}"

    @property
    def task_id(self) -> str:
        return f"{DATASET}__{_slug(self.setting)}-{_slug(self.conversation)}-{_slug(self.target)}"

    @property
    def task_name(self) -> str:
        return f"{DATASET}/{self.task_id}"


def find_target_points(turns: list[dict], target_functions: list[str], unclear_limits: bool) -> list[tuple[int, int, str]]:
    """Upstream's find_target_points / should_skip_duplicate selection rules.

    Every occurrence of a target function in the gold API sequences is a target
    point, except: get_user_inventory only once per conversation; and for the
    unclear config at most 4 per function (get_user_inventory: 1).
    """
    points, counts, added = [], {}, set()
    for t, turn in enumerate(turns):
        for s, call in enumerate(turn.get("api_sequence", [])):
            fn = call["api"]
            if fn not in target_functions:
                continue
            if unclear_limits and counts.get(fn, 0) >= (1 if fn == "get_user_inventory" else 4):
                continue
            if fn == "get_user_inventory" and fn in added:
                continue
            points.append((t, s, fn))
            counts[fn] = counts.get(fn, 0) + 1
            added.add(fn)
    return points


def ensure_upstream(upstream_dir: Path | None, cache_dir: Path) -> Path:
    """Return a checkout of upstream at UPSTREAM_COMMIT (cloned into cache_dir if needed)."""
    if upstream_dir is not None:
        root = upstream_dir
    else:
        root = cache_dir / "WildAGTEval"
        if not (root / ".git").exists():
            cache_dir.mkdir(parents=True, exist_ok=True)
            subprocess.run(["git", "clone", "--quiet", UPSTREAM_REPO, str(root)], check=True)
        subprocess.run(["git", "-C", str(root), "checkout", "--quiet", UPSTREAM_COMMIT], check=True)
    if (root / ".git").exists():
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout.strip()
        if head != UPSTREAM_COMMIT:
            raise SystemExit(f"upstream checkout {root} is at {head}, expected {UPSTREAM_COMMIT}")
    if not (root / DATA_DIR).is_dir():
        raise SystemExit(f"{root} does not look like a WildAGTEval checkout (missing {DATA_DIR})")
    return root


def load_conversation(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def list_test_points(upstream: Path) -> list[TestPoint]:
    points = []
    conv_files = sorted((upstream / DATA_DIR).glob("*.jsonl"))
    for setting, (_, _, tf_file, _) in SETTINGS.items():
        cfg = yaml.safe_load((upstream / API_DIR / "uncertainty_configs" / tf_file).read_text())
        targets = cfg.get("target_functions", [])
        unclear = tf_file == "target_functions_unclear.yaml"
        for f in conv_files:
            for t, s, fn in find_target_points(load_conversation(f), targets, unclear):
                points.append(TestPoint(setting, f.stem, t, s, fn))
    return points


def load_excluded() -> set[tuple[str, str, str]]:
    data = json.loads(EXCLUDED_FILE.read_text())
    return {(e["setting"], e["conversation"], e["target"]) for e in data["excluded"]}


def parity_subset(points: list[TestPoint], upstream: Path) -> list[TestPoint]:
    """~PARITY_FRACTION of the dataset from the paper's 50 conversations, stratified by setting."""
    paper50 = {f.stem for f in (upstream / PAPER50_DIR).glob("*.jsonl")}
    total = round(len(points) * PARITY_FRACTION)
    by_setting = {s: [p for p in points if p.setting == s] for s in SETTINGS}
    # largest-remainder allocation of `total` across settings
    quotas = {s: total * len(v) / len(points) for s, v in by_setting.items()}
    alloc = {s: int(q) for s, q in quotas.items()}
    for s in sorted(quotas, key=lambda s: quotas[s] - alloc[s], reverse=True)[: total - sum(alloc.values())]:
        alloc[s] += 1
    rng = random.Random(PARITY_SEED)
    chosen = []
    for s in SETTINGS:
        pool = sorted((p for p in by_setting[s] if p.conversation in paper50), key=lambda p: p.task_id)
        if alloc[s] > len(pool):
            raise SystemExit(f"parity pool for {s} has {len(pool)} test points, need {alloc[s]}")
        chosen += rng.sample(pool, alloc[s])
    return sorted(chosen, key=lambda p: p.task_id)


def _render(text: str, values: dict[str, str]) -> str:
    for k, v in values.items():
        text = text.replace("{" + k + "}", v)
    return text


class WildAGTEvalAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        upstream_dir: Path | None = None,
        cache_dir: Path | None = None,
        **kwargs,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.upstream = ensure_upstream(upstream_dir, cache_dir or Path.home() / ".cache" / "harbor-wildagteval")

    def selected_points(self) -> list[TestPoint]:
        excluded = load_excluded()
        all_points = list_test_points(self.upstream)
        found = {(p.setting, p.conversation, p.target) for p in all_points}
        missing = excluded - found
        if missing:
            raise SystemExit(f"{len(missing)} excluded test points are not upstream target points: {sorted(missing)[:3]}")
        points = [p for p in all_points if (p.setting, p.conversation, p.target) not in excluded]
        points.sort(key=lambda p: p.task_id)
        if self.split == "parity":
            points = parity_subset(points, self.upstream)
        if self.task_ids:
            wanted = {t if t.startswith(DATASET + "__") else f"{DATASET}__{t}" for t in self.task_ids}
            unknown = wanted - {p.task_id for p in points}
            if unknown:
                raise SystemExit(f"unknown task ids: {sorted(unknown)[:5]}")
            points = [p for p in points if p.task_id in wanted]
        if self.limit is not None:
            points = points[: self.limit]
        return points

    def generate(self, p: TestPoint) -> Path:
        prompt_file, _, _, label = SETTINGS[p.setting]
        prompt_bytes = (self.upstream / API_DIR / "extracted_api" / prompt_file).read_bytes()
        turns = load_conversation(self.upstream / DATA_DIR / f"{p.conversation}.jsonl")
        values = {
            "task_name": p.task_name,
            "setting": p.setting,
            "setting_label": label,
            "setting_keyword": _slug(p.setting),
            "conversation": p.conversation,
            "target": p.target,
            "upstream_commit": UPSTREAM_COMMIT,
            "prompt_file": prompt_file,
            "prompt_sha256": hashlib.sha256(prompt_bytes).hexdigest(),
        }
        task_dir = self.output_dir / p.task_id
        if task_dir.exists():
            if not self.overwrite:
                return task_dir
            shutil.rmtree(task_dir)
        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
        for rel in ("task.toml", "environment/Dockerfile", "environment/docker-compose.yaml", "environment/runtime/Dockerfile"):
            f = task_dir / rel
            f.write_text(_render(f.read_text(), values))
        gold = {
            "main": turns[p.turn]["api_sequence"],
            "next_turn": turns[p.turn + 1]["api_sequence"] if p.turn + 1 < len(turns) else None,
        }
        (task_dir / "solution" / "gold.json").write_text(json.dumps(gold, indent=1, ensure_ascii=False) + "\n")
        # Which test point the runtime's verdict must be about (checked by tests/score.py).
        expected = {"setting": p.setting, "conversation": p.conversation, "target": p.target}
        (task_dir / "tests" / "expected.json").write_text(json.dumps(expected, indent=1) + "\n")
        for rel in ("solution/solve.sh", "tests/test.sh", "environment/wildagt"):
            (task_dir / rel).chmod(0o755)
        return task_dir

    def run(self) -> None:
        points = self.selected_points()
        if self.split == "parity" and self.output_dir.is_dir():
            # A dataset directory is run as a whole, so the parity split must not
            # land next to tasks from another split or an earlier generation.
            wanted = {p.task_id for p in points}
            others = sorted(d.name for d in self.output_dir.iterdir() if d.name.startswith(DATASET + "__") and d.name not in wanted)
            if others:
                raise SystemExit(
                    f"{self.output_dir} holds {len(others)} tasks outside the parity split (e.g. {others[0]}); "
                    "use an empty or parity-only --output-dir"
                )
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for p in points:
            self.generate(p)
        print(f"Generated {len(points)} tasks in {self.output_dir} (split={self.split})")
