"""P-Bench -> Harbor adapter.

P-Bench (Fisher-R1: Training LLM Agents for Reliable Hypothesis Testing,
arXiv:2608.07437) is 425 hypothesis-testing tasks across economics, biology,
and medicine. Each task gives a research question and a CSV dataset; the
agent must pick a method, compute a p-value, and state a decision.

The officially adapted/registered scope is the Hard split only (222 tasks):
per organizer guidance, P-Easy is already ~70% saturated by current models
and was excluded from this adapter. --split full/easy remain available for
local experimentation but are not part of the published dataset.

This adapter downloads the pinned HF snapshot (May2222/P-Bench), reads its
shipped manifest.parquet/splits.json, and writes one Harbor task directory
per selected upstream task. It does not import, execute, or vendor code from
the Fisher-R1 GitHub repository (no LICENSE file); the verifier implements the
Strict/Raw metric as defined in the Fisher-R1 paper.
"""

import hashlib
import json
import random
import re
import shutil
from collections import defaultdict
from pathlib import Path

from huggingface_hub import hf_hub_download
import pandas as pd

HF_REPO_ID = "May2222/P-Bench"
HF_REVISION = "402205db5904b45b3f1f0aca895980f712fd61d3"
R_VERSION = "4.4.3"

ORG = "p-bench"
BENCHMARK = "p-bench"

PARITY_SEED = 42
# Hard-only scope (organizer guidance, 2026-12-07): 22/222 ~= 9.9%, preserving
# the same parity fraction originally proposed for the full 425-task set
# (20 Easy + 22 Hard = 42/425 ~= 9.9%), now applied to the narrowed
# population. Category-only stratification -- the difficulty dimension no
# longer applies since every selected task is Hard.
PARITY_TARGETS = {"Hard": 22}

TEMPLATE_DIR = Path(__file__).parent / "task-template"
# Frozen output of select_parity_subset(manifest) at HF_REVISION; `--split
# parity` reads this list so the parity tasks can never drift.
PARITY_IDS_PATH = Path(__file__).parent / "parity_task_ids.txt"


def load_parity_task_ids() -> list[str]:
    return [line.strip() for line in PARITY_IDS_PATH.read_text().splitlines() if line.strip()]

_SANITIZE_RE = re.compile(r"[^a-z0-9._-]+")


def sanitize(upstream_task_id: str) -> str:
    """Derive a stable, registry-safe folder/name component from an
    upstream task_id ("<category>/<task_name>")."""
    name = upstream_task_id.lower().replace("/", "-")
    name = _SANITIZE_RE.sub("-", name)
    return name.strip("-")


def _apportion(counts: dict, target: int) -> dict:
    """Largest-remainder apportionment of `target` seats across `counts`
    (category -> pool size), capped at each category's pool size, summing
    to exactly `target` whenever the combined pool is >= target.

    Standard largest-remainder method: each category first gets
    floor(exact share), then leftover seats go one-per-category, in order
    of largest fractional remainder (ties broken by category name for
    determinism). A category already at its pool cap cannot receive a
    leftover seat; if a single pass can't place every leftover seat because
    several categories hit their cap simultaneously, a further pass over the
    same order (skipping capped categories) places the rest.
    """
    total = sum(counts.values())
    if total <= target:
        return dict(counts)

    exact = {k: v * target / total for k, v in counts.items()}
    quota = {k: min(counts[k], int(exact[k])) for k in counts}
    remainder = target - sum(quota.values())

    order = sorted(counts, key=lambda k: (-(exact[k] - int(exact[k])), k))
    while remainder > 0:
        placed_this_pass = False
        for k in order:
            if remainder <= 0:
                break
            if quota[k] < counts[k]:
                quota[k] += 1
                remainder -= 1
                placed_this_pass = True
        if not placed_this_pass:
            break  # no capacity left anywhere; unreachable given total > target
    return quota


def _derive_seed(seed: int, *parts: str) -> int:
    """Deterministic integer seed derived from `seed` and string `parts`.

    `random.Random` only accepts int/float/str/bytes seeds and Python's
    built-in `hash()` is not stable across processes for strings, so a
    per-stratum RNG is derived via SHA-256 instead of `hash((seed, part))`.
    """
    digest = hashlib.sha256(f"{seed}:{':'.join(parts)}".encode()).hexdigest()
    return int(digest[:16], 16)


def select_parity_subset(
    manifest: pd.DataFrame, seed: int = PARITY_SEED, targets: dict = None
) -> set:
    """Deterministic stratified sample for `--split parity`.

    Stratifies by difficulty (outer) then by method category (inner), using
    largest-remainder apportionment so category quotas sum exactly to each
    difficulty's target without ever exceeding a stratum's actual pool size
    (no impossible coverage is promised for sparse categories, e.g. `tobit`
    with only 2 tasks total). Sampling within a category is done with a
    seeded `random.Random` over a sorted task_id list, so re-running this
    function (same manifest, same seed) reproduces an identical subset. Its
    output at HF_REVISION is frozen in parity_task_ids.txt (tests check that).
    """
    targets = targets or PARITY_TARGETS
    selected: set = set()
    for difficulty, target in targets.items():
        pool = manifest[manifest["difficulty"] == difficulty]
        by_category = defaultdict(list)
        for task_id in sorted(pool["task_id"]):
            category = pool.loc[pool["task_id"] == task_id, "category"].iloc[0]
            by_category[category].append(task_id)

        pool_sizes = {cat: len(ids) for cat, ids in by_category.items()}
        quota = _apportion(pool_sizes, min(target, sum(pool_sizes.values())))

        rng = random.Random(_derive_seed(seed, difficulty))
        for category, ids in sorted(by_category.items()):
            k = quota.get(category, 0)
            ids_sorted = sorted(ids)
            chosen = rng.sample(ids_sorted, k) if k else []
            selected.update(chosen)
    return selected


class PBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        split: str = "full",
        hf_cache_dir: str | None = None,
        **kwargs,
    ):
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = (split or "full").lower()
        if self.split not in {"full", "easy", "hard", "parity"}:
            raise ValueError(
                f"--split must be one of full/easy/hard/parity, got {split!r}"
            )
        self.hf_cache_dir = hf_cache_dir

    def _hf_download(self, filename: str) -> Path:
        return Path(
            hf_hub_download(
                repo_id=HF_REPO_ID,
                repo_type="dataset",
                revision=HF_REVISION,
                filename=filename,
                cache_dir=self.hf_cache_dir,
            )
        )

    def _load_manifest(self) -> pd.DataFrame:
        manifest_path = self._hf_download("data/manifest.parquet")
        splits_path = self._hf_download("splits.json")
        manifest = pd.read_parquet(manifest_path)
        splits = json.loads(splits_path.read_text())

        mismatched = [
            task_id
            for task_id in manifest["task_id"]
            if splits.get(task_id) != manifest.loc[
                manifest["task_id"] == task_id, "difficulty"
            ].iloc[0]
        ]
        if mismatched:
            raise ValueError(
                f"splits.json disagrees with manifest difficulty for: "
                f"{mismatched[:5]}"
            )
        return manifest.sort_values("task_id").reset_index(drop=True)

    def _select(self, manifest: pd.DataFrame) -> pd.DataFrame:
        selected = manifest
        if self.split == "easy":
            selected = selected[selected["difficulty"] == "Easy"]
        elif self.split == "hard":
            selected = selected[selected["difficulty"] == "Hard"]
        elif self.split == "parity":
            subset_ids = set(load_parity_task_ids())
            hard_ids = set(manifest.loc[manifest["difficulty"] == "Hard", "task_id"])
            if not subset_ids <= hard_ids:
                raise ValueError(
                    f"frozen parity IDs not in P-Hard: {sorted(subset_ids - hard_ids)}"
                )
            selected = selected[selected["task_id"].isin(subset_ids)]

        if self.task_ids:
            # Accept any of: the raw upstream task_id, the sanitized folder
            # name, or the full Harbor registry name -- all map back to one
            # upstream task_id.
            lookup = {}
            for task_id in manifest["task_id"]:
                folder = sanitize(task_id)
                harbor_name = f"{ORG}/{BENCHMARK}__{folder}"
                for key in (task_id.lower(), folder, harbor_name.lower()):
                    lookup[key] = task_id

            wanted_task_ids = set()
            missing = []
            for requested in self.task_ids:
                resolved = lookup.get(requested.lower())
                if resolved is None:
                    missing.append(requested)
                else:
                    wanted_task_ids.add(resolved)
            if missing:
                raise ValueError(f"--task-ids not found in P-Bench: {missing}")

            in_split = set(selected["task_id"])
            not_in_split = sorted(wanted_task_ids - in_split)
            if not_in_split:
                raise ValueError(
                    f"--task-ids resolved but not part of --split {self.split!r}: "
                    f"{not_in_split}"
                )
            selected = selected[selected["task_id"].isin(wanted_task_ids)]

        selected = selected.sort_values("task_id").reset_index(drop=True)
        if self.limit is not None:
            selected = selected.iloc[: max(0, self.limit)]
        return selected

    def _render(self, template_path: Path, **kwargs) -> str:
        content = template_path.read_text()
        for key, value in kwargs.items():
            content = content.replace("{" + key + "}", str(value))
        return content

    def _generate_one(self, row) -> bool:
        folder_name = sanitize(row.task_id)
        task_dir = self.output_dir / folder_name
        if task_dir.exists():
            if not self.overwrite:
                return False
            shutil.rmtree(task_dir)
        env_dir = task_dir / "environment"
        sol_dir = task_dir / "solution"
        tests_dir = task_dir / "tests"
        for d in (env_dir, sol_dir, tests_dir):
            d.mkdir(parents=True, exist_ok=True)

        task_toml = self._render(
            TEMPLATE_DIR / "task.toml",
            task_id=folder_name,
            category=row.category,
            difficulty=row.difficulty.lower(),
        )
        (task_dir / "task.toml").write_text(task_toml)

        question_path = self._hf_download(row.question_path)
        question_text = question_path.read_text().strip()
        instruction_md = self._render(
            TEMPLATE_DIR / "instruction.md",
            question=question_text,
            r_version=R_VERSION,
        )
        (task_dir / "instruction.md").write_text(instruction_md)

        dockerfile = self._render(
            TEMPLATE_DIR / "environment" / "Dockerfile",
            dataset_copy="COPY dataset.csv /workspace/dataset.csv",
        )
        (env_dir / "Dockerfile").write_text(dockerfile)
        dataset_path = self._hf_download(row.dataset_path)
        shutil.copy2(dataset_path, env_dir / "dataset.csv")

        answer_key_path = self._hf_download(row.answer_key_path)
        gold = json.loads(answer_key_path.read_text())
        answer_json = json.dumps(
            {"p_value": gold["p_value"], "decision": gold["decision"]}
        )
        solve_sh = self._render(
            TEMPLATE_DIR / "solution" / "solve.sh", answer_json=answer_json
        )
        (sol_dir / "solve.sh").write_text(solve_sh)
        (sol_dir / "solve.sh").chmod(0o755)

        shutil.copy2(answer_key_path, tests_dir / "answer_key.json")
        shutil.copy2(
            TEMPLATE_DIR / "tests" / "grade_pbench.py",
            tests_dir / "grade_pbench.py",
        )
        shutil.copy2(TEMPLATE_DIR / "tests" / "test.sh", tests_dir / "test.sh")
        (tests_dir / "test.sh").chmod(0o755)
        (tests_dir / "grade_pbench.py").chmod(0o755)
        return True

    def run(self) -> dict:
        self.output_dir.mkdir(parents=True, exist_ok=True)
        manifest = self._load_manifest()
        selected = self._select(manifest)

        generated = 0
        skipped = 0
        for row in selected.itertuples(index=False):
            if self._generate_one(row):
                generated += 1
            else:
                skipped += 1
        return {
            "selected": len(selected),
            "generated": generated,
            "skipped": skipped,
        }
