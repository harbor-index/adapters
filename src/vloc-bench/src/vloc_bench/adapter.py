"""Harbor adapter for VLoc Bench (arXiv 2609.15939, cisco-foundation-ai/vulnerability-localization-benchmark).

VLoc Bench gives an agent a CWE description and a read-only checkout of a repository just before a security
fix, and asks it to name the files that contain the weakness. This adapter covers Phase A (the vulnerable
snapshot, scored by File F1). One Harbor task per manifest entry:

* ``environment/``  Ubuntu 24.04 sandbox like upstream's, with the vulnerable snapshot downloaded from GitHub at
  build time and verified by upstream's own downloader (content MD5). The snapshot is read-only for the agent.
* ``tests/``        upstream's ``scoring.py`` unchanged plus a small verifier that reads ``answer.json``;
  graded in a separate verifier sandbox that receives only the agent's output directory.
* ``solution/``     the ground-truth files, as upstream scores them (code files, tests excluded).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

BENCHMARK_REPO_URL = (
    "https://github.com/cisco-foundation-ai/vulnerability-localization-benchmark.git"
)
BENCHMARK_COMMIT = "fa50b671aa0b954d73691d6ef8d592d42a2ac1e0"

TEMPLATE_DIR = Path(__file__).parent / "task-template"
CACHE_DIR = Path.home() / ".cache" / "harbor-adapters" / "vloc-bench"

# Deterministic parity subset: stratified by ecosystem (about 5% of the adapted entries).
PARITY_PER_ECOSYSTEM = {"go": 11, "maven": 5, "npm": 4, "pip": 3, "rust": 2}
PARITY_MAX_UNZIPPED_KB = 100_000

# Entries left out because no correct reading of the code can be scored fairly. Each reason was checked
# against the pinned manifest and the MD5-verified snapshot (see README, Notes & Caveats).
EXCLUDED_ENTRIES = {
    "1l75711K": "the 'vulnerable' commit already contains the fix: its files match the fixed commit, "
    "so the 13 listed files are unchanged and an empty answer scores 0",
    "mVAsmgN3": "both ground-truth files are documentation examples added by the fix and are not in the snapshot",
    "i6zaOEyo": "the only ground-truth file is a class added by the fix and is not in the snapshot",
}

# The repository of this entry was deleted on GitHub, but a public copy of the vulnerable commit exists.
# The snapshot is still verified against the manifest's content MD5, so a wrong copy would fail the build.
# The task metadata keeps the original repository name; the instruction does not name the repository.
SNAPSHOT_OVERRIDES = {
    "wyfFZf7k": {
        "snapshot_repo": "Alevsk/console",
        "vulnerable_commit_sha": "0086aa8f64e9c37c59756da2608d141e34240956",
    },
}


def _sanitize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _render(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout.strip()


def _is_mirror_entry(row: dict[str, str]) -> bool:
    """Entries whose repository was deleted upstream (their mirror zips are not in the public repo)."""
    try:
        return json.loads(row.get("notes") or "{}").get("error_type") == "repo_deleted"
    except (json.JSONDecodeError, TypeError, AttributeError):
        return False


def build_cwe_text(raw: str) -> str:
    """Same text upstream's build_user_prompt() puts in the prompt."""
    try:
        descriptions = json.loads(raw) if raw else []
    except json.JSONDecodeError:
        descriptions = [raw]
    return "\n\n".join(descriptions) if descriptions else "Unknown vulnerability class"


class VLocBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        benchmark_dir: Path | None = None,
        split: str = "full",
        allow_unpinned: bool = False,
        **kwargs,
    ):
        if split not in ("full", "parity"):
            raise ValueError("split must be 'full' or 'parity'")
        self.output_dir = Path(output_dir)
        if limit is not None and limit < 0:
            raise SystemExit("--limit must be >= 0")
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.benchmark_dir = (
            Path(benchmark_dir) if benchmark_dir else self._clone_benchmark()
        )
        self._verify_source_pin(allow_unpinned)

    # ------------------------------------------------------------------ source
    @staticmethod
    def _clone_benchmark() -> Path:
        target = (
            CACHE_DIR / f"vulnerability-localization-benchmark-{BENCHMARK_COMMIT[:7]}"
        )
        if not (target / ".git").exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(target, ignore_errors=True)
            subprocess.run(
                ["git", "clone", "--quiet", BENCHMARK_REPO_URL, str(target)], check=True
            )
            subprocess.run(
                ["git", "checkout", "--quiet", BENCHMARK_COMMIT], cwd=target, check=True
            )
        return target

    def _verify_source_pin(self, allow_unpinned: bool) -> None:
        head = _git("rev-parse", "HEAD", cwd=self.benchmark_dir)
        dirty = _git("status", "--porcelain", cwd=self.benchmark_dir)
        problems = []
        if head != BENCHMARK_COMMIT:
            problems.append(f"HEAD is {head}, expected {BENCHMARK_COMMIT}")
        if dirty:
            problems.append("working tree has uncommitted changes")
        if problems and not allow_unpinned:
            raise SystemExit(
                f"benchmark checkout {self.benchmark_dir} is not the pinned commit: "
                + "; ".join(problems)
                + ". Use a clean checkout of that commit, or pass --allow-unpinned."
            )
        if problems:
            print("WARNING (--allow-unpinned): " + "; ".join(problems))
        self.benchmark_commit = head

    # --------------------------------------------------------------- selection
    def _load_entries(self) -> list[dict[str, str]]:
        path = self.benchmark_dir / "data" / "manifest.csv"
        with path.open(encoding="utf-8", newline="") as handle:
            rows = []
            for r in csv.DictReader(handle):
                if r["alpha_id"] in EXCLUDED_ENTRIES:
                    continue
                if _is_mirror_entry(r):
                    override = SNAPSHOT_OVERRIDES.get(r["alpha_id"])
                    if override is None:
                        continue
                    r = {**r, **override}
                rows.append(r)
        names = [_sanitize(r["alpha_id"]) for r in rows]
        if len(set(names)) != len(names):
            raise SystemExit(
                "task names collide after lower-casing alpha_id; adjust _sanitize"
            )
        return sorted(rows, key=lambda r: r["alpha_id"])

    @staticmethod
    def parity_subset(rows: list[dict[str, str]]) -> list[str]:
        chosen: list[str] = []
        for ecosystem, count in PARITY_PER_ECOSYSTEM.items():
            pool = [
                r
                for r in rows
                if r["ecosystem"] == ecosystem
                and int(float(r["vulnerable_unzip_kb"] or 0)) <= PARITY_MAX_UNZIPPED_KB
            ]
            pool.sort(key=lambda r: hashlib.sha256(r["alpha_id"].encode()).hexdigest())
            chosen += [r["alpha_id"] for r in pool[:count]]
        return sorted(chosen)

    def _select(self) -> list[dict[str, str]]:
        rows = self._load_entries()
        if self.split == "parity":
            wanted = set(self.parity_subset(rows))
            rows = [r for r in rows if r["alpha_id"] in wanted]
        if self.task_ids:
            ids = set(self.task_ids)
            known = {r["alpha_id"] for r in rows} | {
                _sanitize(r["alpha_id"]) for r in rows
            }
            unknown = sorted(ids - known)
            if unknown:
                raise SystemExit(
                    f"Unknown --task-ids (use the alpha_id, e.g. Zd2371xo): {', '.join(unknown)}"
                )
            rows = [
                r
                for r in rows
                if r["alpha_id"] in ids or _sanitize(r["alpha_id"]) in ids
            ]
        return rows[: self.limit] if self.limit is not None else rows

    # --------------------------------------------------------------- generation
    def run(self) -> None:
        rows = self._select()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        if self.overwrite:
            # Regenerating over a tree from an older adapter commit: drop tasks that are now excluded.
            for alpha_id in EXCLUDED_ENTRIES:
                stale = self.output_dir / ("vloc-" + _sanitize(alpha_id))
                if stale.is_dir():
                    shutil.rmtree(stale)
                    print(f"removed {stale.name} (excluded entry)")
        generated = sum(1 for row in rows if self._generate_task(row))
        skipped = len(rows) - generated
        suffix = f" ({skipped} skipped; use --overwrite)" if skipped else ""
        print(f"Generated {generated} task(s) in {self.output_dir}{suffix}")

    def _generate_task(self, row: dict[str, str]) -> bool:
        """Render one task in a private staging directory, then move it into place when it is complete.

        An existing task is kept until the new one is fully rendered, and a failed run leaves no
        half-written directory behind. Each call stages in its own uniquely named directory, so two
        generator runs on the same output directory do not collide.
        """
        task_name = "vloc-" + _sanitize(row["alpha_id"])
        final_dir = self.output_dir / task_name
        if final_dir.exists() and not self.overwrite:
            print(f"skip {task_name} (exists; use --overwrite)")
            return False
        stage_root = Path(
            tempfile.mkdtemp(prefix=f".{task_name}-", dir=self.output_dir)
        )
        task_dir = stage_root / task_name
        try:
            self._render_task(row, task_name, task_dir)
            if final_dir.exists():
                shutil.rmtree(final_dir)
            task_dir.rename(final_dir)
        finally:
            shutil.rmtree(stage_root, ignore_errors=True)
        return True

    def _render_task(self, row: dict[str, str], task_name: str, task_dir: Path) -> None:
        shutil.copytree(
            TEMPLATE_DIR,
            task_dir,
            ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
        )

        cwes = json.loads(row.get("cwes") or "[]")
        values = {
            "TASK_NAME": task_name,
            "ALPHA_ID": row["alpha_id"],
            "REPOSITORY": row["repo_full_name"],
            "ECOSYSTEM": row["ecosystem"],
            "LANGUAGE": row["language"] or "unknown",
            "SEVERITY": row["severity"],
            "CWE_IDS": ", ".join(cwes) if cwes else "an unspecified weakness class",
            "CWE_TEXT": build_cwe_text(row.get("cwe_description", "")),
            "BENCHMARK_COMMIT": self.benchmark_commit,
        }
        for relative in ("task.toml", "instruction.md", "solution/solve.sh"):
            path = task_dir / relative
            path.write_text(
                _render(path.read_text(encoding="utf-8"), values), encoding="utf-8"
            )
        (task_dir / "solution" / "solve.sh").chmod(0o755)
        (task_dir / "tests" / "test.sh").chmod(0o755)

        # Ground truth never enters the agent's environment: it lives only in tests/ and solution/.
        raw_gt = json.loads(row["ground_truth_files"])
        (task_dir / "tests" / "expected.json").write_text(
            json.dumps({"ground_truth_files": raw_gt}, indent=2) + "\n",
            encoding="utf-8",
        )
        self._write_oracle(task_dir, raw_gt)

        # Upstream code and the fields needed to rebuild the snapshot, kept unmodified.
        data_dir = self.benchmark_dir / "data"
        shutil.copyfile(
            data_dir / "downloader_and_verifier.py",
            task_dir / "environment" / "downloader_and_verifier.py",
        )
        (task_dir / "environment" / "entry.json").write_text(
            json.dumps(
                {
                    "alpha_id": row["alpha_id"],
                    "repo": row.get("snapshot_repo") or row["repo_full_name"],
                    "vulnerable_commit_sha": row["vulnerable_commit_sha"],
                    "vulnerable_content_md5": row["vulnerable_content_md5"],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )
        shutil.copyfile(
            self.benchmark_dir
            / "src"
            / "vulnerability_localization_benchmark"
            / "scoring.py",
            task_dir / "tests" / "scoring.py",
        )

    def _write_oracle(self, task_dir: Path, raw_gt: list[str]) -> None:
        # Imported lazily from the pinned checkout so the oracle uses upstream's own filter.
        import importlib.util

        spec = importlib.util.spec_from_file_location(
            "vloc_scoring",
            self.benchmark_dir
            / "src"
            / "vulnerability_localization_benchmark"
            / "scoring.py",
        )
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        files = module.filter_ground_truth(raw_gt)
        (task_dir / "solution" / "answer.json").write_text(
            json.dumps({"files": files}, indent=2) + "\n", encoding="utf-8"
        )
