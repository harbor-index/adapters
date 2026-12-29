"""Harbor adapter for MCP-RepairBench (arXiv 2611.39113, github.com/mcp-repair/mcp-repair-bench).

One Harbor task is generated per benchmark case (60 in release v1.0.0):

* ``environment/``  Python image (digest-pinned, taken from the upstream case Dockerfile) with
  the case's *buggy* source tree, downloaded from the public v1.0.0 GitHub release and
  checksum-verified at build time. No evaluator code or fixed source is visible to the agent.
* ``tests/``        upstream's shared runner and the case's ``repro.py`` / ``metadata.json``,
  unchanged, plus a ``Dockerfile`` so grading runs in a separate offline verifier sandbox that
  receives only the agent's ``/workspace/repo``.
* ``solution/``     ``fix.patch`` (fixed tree minus buggy tree, built from the release archives
  and checked to reproduce the fixed tree); the oracle applies it with no network access.

Grading is upstream's own: ``repro.py --variant fixed --repo-dir <repo>`` exits 0 only if the
repaired behavior and the preservation checks hold (no comparison with the developer patch).
"""

from __future__ import annotations

import csv
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
import urllib.request
from pathlib import Path

BENCHMARK_REPO_URL = "https://github.com/mcp-repair/mcp-repair-bench.git"
BENCHMARK_TAG = "v1.0.0"
BENCHMARK_COMMIT = "70e3025ee7008a10fb2d6d30a97cca08bca368d5"
RELEASE_DOWNLOAD = "https://github.com/mcp-repair/mcp-repair-bench/releases/download/" + BENCHMARK_TAG
DEFAULT_CONDITION = "issue-only"
CONDITIONS = {
    "issue-only": ("issue-only", "assembled_agent_visible_issue"),
    "specified": ("specified", "assembled_agent_visible_task"),
}

# Fallback environment for the one case whose upstream Dockerfile builds FROM another
# published (arm64-only) image instead of a base image.
DEFAULT_BASE = (
    "FROM python:3.12-slim@sha256:c3d81d25b3154142b0b42eb1e61300024426268edeb5b5a26dd7ddf64d9daf28\n\n"
    "RUN apt-get update && apt-get install -y --no-install-recommends git ca-certificates curl \\\n"
    "    && rm -rf /var/lib/apt/lists/*\n\n"
    "RUN python -m pip install --no-cache-dir pytest uv"
)

PARITY_SIZE = 16

# The only two cases whose evaluator installs packages with uv at verification time. Their verifier
# keeps network access, pins what uv may resolve (UV_EXCLUDE_NEWER, also set in task.toml) and starts
# with a pre-filled uv cache so a slow connection cannot hit the evaluator's own 240 s timeout.
UV_FREEZE_DATE = "2026-07-16T00:00:00Z"
_WARM_FETCH = (
    "RUN set -eux; \\\n"
    "    mkdir -p /tmp/warm/repo; \\\n"
    '    curl -fsSL -o /tmp/warm/asset.tar "{{ASSET_URL}}"; \\\n'
    '    echo "{{ASSET_SHA256}}  /tmp/warm/asset.tar" | sha256sum -c -; \\\n'
    "    tar -xf /tmp/warm/asset.tar -C /tmp/warm buggy.tar.gz; \\\n"
    "    tar -xzf /tmp/warm/buggy.tar.gz -C /tmp/warm/repo; \\\n"
)
UV_WARMUPS = {
    # case_0210 runs `uv sync --locked`. UV_EXCLUDE_NEWER must NOT be set: it makes uv ignore the lock
    # file, and --locked then fails. The cache is filled from the fixed tree (the tree the oracle runs).
    "case_0210_milvus_sse_port": (
        "\n# Pre-fill the uv cache with the locked dependencies (case_0210 runs `uv sync --locked`).\n"
        "# Best effort: a failed warm-up only leaves the cache cold, it never fails the image build.\n"
        "ENV UV_CACHE_DIR=/opt/uv-cache\n" + _WARM_FETCH.replace("buggy", "fixed") +
        '    (cd /tmp/warm/repo && uv sync --locked --quiet --python "$(command -v python)") '
        '|| echo "uv cache warm-up failed; continuing with a cold cache"; \\\n'
        "    rm -rf /tmp/warm\n\n"
    ),
    # case_0211 resolves dependencies at verification time, so it is frozen to the release date.
    "case_0211_neo4j_fakeredis_startup": (
        "\n# Pre-fill the uv cache with the frozen issue environment (case_0211 runs `uv pip install`).\n"
        "# Best effort: a failed warm-up only leaves the cache cold, it never fails the image build.\n"
        f"ENV UV_CACHE_DIR=/opt/uv-cache UV_EXCLUDE_NEWER={UV_FREEZE_DATE}\n" + _WARM_FETCH +
        '    (uv venv --quiet --python "$(command -v python)" /tmp/warm/venv '
        "&& VIRTUAL_ENV=/tmp/warm/venv uv pip install --quiet /tmp/warm/repo/servers/mcp-neo4j-cypher "
        '"fastmcp<=2.14.6" pydocket==0.18.2 fakeredis==2.35.0) '
        '|| echo "uv cache warm-up failed; continuing with a cold cache"; \\\n'
        "    rm -rf /tmp/warm\n\n"
    ),
}

TEMPLATE_DIR = Path(__file__).parent / "task-template"
CACHE_DIR = Path.home() / ".cache" / "harbor-adapters" / "mcp-repairbench"


def _sanitize(value: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def _render(text: str, values: dict[str, str]) -> str:
    for key, value in values.items():
        text = text.replace("{{" + key + "}}", value)
    return text


def _toml_list(items: list[str]) -> str:
    return "[" + ", ".join(json.dumps(i) for i in items) + "]"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


def _base_and_run(dockerfile: str) -> str:
    """Keep FROM and RUN steps of the upstream case Dockerfile; drop COPY/WORKDIR/ENTRYPOINT.

    ``curl`` is added to the apt install line because the source tree is fetched at build time.
    """
    if re.search(r"^FROM\s+ghcr\.io/", dockerfile, flags=re.MULTILINE):
        return DEFAULT_BASE
    kept: list[str] = []
    in_run = False
    for line in dockerfile.splitlines():
        if in_run:
            kept.append(line)
            in_run = line.rstrip().endswith("\\")
            continue
        if line.startswith("FROM "):
            kept.append(line)
            kept.append("")
        elif line.startswith("RUN "):
            kept.append(line)
            in_run = line.rstrip().endswith("\\")
            if not in_run:
                kept.append("")
    text = "\n".join(kept).strip()
    text = text.replace("git ca-certificates", "git ca-certificates curl", 1)
    if "curl" not in text:
        raise ValueError("could not add curl to case Dockerfile base steps")
    return text


class MCPRepairBenchAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        benchmark_dir: Path | None = None,
        condition: str = DEFAULT_CONDITION,
        split: str = "full",
        allow_unpinned: bool = False,
        **kwargs,
    ):
        if condition not in CONDITIONS:
            raise ValueError(f"condition must be one of {sorted(CONDITIONS)}")
        if split not in ("full", "parity"):
            raise ValueError("split must be 'full' or 'parity'")
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.condition = condition
        self.split = split
        self.benchmark_dir = Path(benchmark_dir) if benchmark_dir else self._clone_benchmark()
        self._verify_source_pin(allow_unpinned)

    # ------------------------------------------------------------------ source
    @staticmethod
    def _clone_benchmark() -> Path:
        target = CACHE_DIR / f"mcp-repair-bench-{BENCHMARK_COMMIT[:7]}"
        if not (target / ".git").exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.rmtree(target, ignore_errors=True)
            subprocess.run(
                ["git", "clone", "--quiet", "--depth", "1", "--branch", BENCHMARK_TAG, BENCHMARK_REPO_URL, str(target)],
                check=True,
            )
        return target

    def _verify_source_pin(self, allow_unpinned: bool) -> None:
        """Require the checkout to be the release commit with a clean tree (reproducible tasks)."""
        head = _git("rev-parse", "HEAD", cwd=self.benchmark_dir)
        dirty = _git("status", "--porcelain", cwd=self.benchmark_dir)
        problems = []
        if head != BENCHMARK_COMMIT:
            problems.append(f"HEAD is {head}, expected release {BENCHMARK_TAG} commit {BENCHMARK_COMMIT}")
        if dirty:
            problems.append("working tree has uncommitted changes")
        if problems and not allow_unpinned:
            raise SystemExit(
                f"benchmark checkout {self.benchmark_dir} is not the pinned release: "
                + "; ".join(problems)
                + ". Use a clean checkout of the tag, or pass --allow-unpinned to override."
            )
        if problems:
            print("WARNING (--allow-unpinned): " + "; ".join(problems))
        self.benchmark_commit = head

    def _load_cases(self) -> list[dict]:
        manifest = json.loads((self.benchmark_dir / "benchmark" / "manifest.json").read_text(encoding="utf-8"))
        cases = []
        for entry in sorted(manifest["cases"], key=lambda c: c["case_id"]):
            meta = json.loads((self.benchmark_dir / entry["metadata_path"]).read_text(encoding="utf-8"))
            cases.append(
                {
                    "case_id": entry["case_id"],
                    "repo": meta["provenance"].get("canonical_repo") or meta.get("repo", ""),
                    "group": meta.get("labels", {}).get("fault_group", ""),
                }
            )
        return cases

    @staticmethod
    def parity_subset(cases: list[dict], size: int = PARITY_SIZE) -> list[str]:
        """Deterministic stratified subset: every fault group at least once, then as many
        distinct repositories as possible (one case per repository, larger repositories first).
        """
        chosen: list[str] = []
        used_repos: set[str] = set()

        def pick(candidates: list[dict]) -> None:
            for case in candidates:
                if case["repo"] not in used_repos and case["case_id"] not in chosen:
                    chosen.append(case["case_id"])
                    used_repos.add(case["repo"])
                    return
            for case in candidates:
                if case["case_id"] not in chosen:
                    chosen.append(case["case_id"])
                    return

        by_group: dict[str, list[dict]] = {}
        for case in cases:
            by_group.setdefault(case["group"], []).append(case)
        for group in sorted(by_group, key=lambda g: (len(by_group[g]), g)):
            pick(by_group[group])

        by_repo: dict[str, list[dict]] = {}
        for case in cases:
            by_repo.setdefault(case["repo"], []).append(case)
        for repo in sorted(by_repo, key=lambda r: (-len(by_repo[r]), r)):
            if len(chosen) >= size:
                break
            if repo not in used_repos:
                pick(by_repo[repo])
        return sorted(chosen)

    def _case_ids(self) -> list[str]:
        cases = self._load_cases()
        ids = [c["case_id"] for c in cases]
        if self.split == "parity":
            ids = self.parity_subset(cases)
        if self.task_ids:
            wanted = set(self.task_ids)
            ids = [i for i in ids if i in wanted or _sanitize(i) in wanted]
        if self.limit is not None:
            ids = ids[: self.limit]
        return ids

    def _asset_index(self) -> dict[str, dict[str, str]]:
        path = self.benchmark_dir / "assets" / "source_release_assets.csv"
        with path.open(encoding="utf-8", newline="") as handle:
            return {row["case_id"]: row for row in csv.DictReader(handle)}

    def _archive_index(self) -> dict[tuple[str, str], dict[str, str]]:
        path = self.benchmark_dir / "assets" / "source_archive_index.csv"
        with path.open(encoding="utf-8", newline="") as handle:
            return {(row["case_id"], row["variant"]): row for row in csv.DictReader(handle)}

    # ------------------------------------------------------------------ assets
    def _fetch_asset(self, asset: dict[str, str]) -> Path:
        """Download one release asset into the cache and verify its SHA-256."""
        cached = CACHE_DIR / "assets" / asset["asset_name"]
        if cached.is_file() and _sha256(cached) == asset["asset_sha256"]:
            return cached
        cached.parent.mkdir(parents=True, exist_ok=True)
        partial = cached.with_suffix(".part")
        with urllib.request.urlopen(f"{RELEASE_DOWNLOAD}/{asset['asset_name']}") as response, partial.open("wb") as out:
            shutil.copyfileobj(response, out)
        if _sha256(partial) != asset["asset_sha256"]:
            partial.unlink(missing_ok=True)
            raise SystemExit(f"checksum mismatch for {asset['asset_name']}")
        partial.replace(cached)
        return cached

    def _build_fix_patch(self, case_id: str, asset: dict[str, str], buggy_sha: str, fixed_sha: str) -> tuple[bytes, bool]:
        """Return (patch, reproduces_fixed_tree): git patch turning the buggy tree into the fixed tree."""
        archive = self._fetch_asset(asset)
        with tempfile.TemporaryDirectory(prefix="mcprb-") as tmp:
            root = Path(tmp)
            subprocess.run(["tar", "-xf", str(archive), "-C", tmp, "buggy.tar.gz", "fixed.tar.gz"], check=True)
            if _sha256(root / "buggy.tar.gz") != buggy_sha or _sha256(root / "fixed.tar.gz") != fixed_sha:
                raise SystemExit(f"{case_id}: inner archive checksum mismatch")
            for name, directory in (("buggy.tar.gz", "a"), ("fixed.tar.gz", "b")):
                (root / directory).mkdir()
                subprocess.run(["tar", "-xzf", str(root / name), "-C", str(root / directory)], check=True)
            diff = subprocess.run(
                ["git", "diff", "--no-index", "--binary", "--no-renames", "--full-index", "a", "b"],
                cwd=root,
                capture_output=True,
            )
            if diff.returncode not in (0, 1):
                raise SystemExit(f"{case_id}: git diff failed: {diff.stderr.decode(errors='replace')}")
            patch = diff.stdout
            # Check: applying the patch to the buggy tree must reproduce the fixed tree.
            shutil.copytree(root / "a", root / "check", symlinks=True)
            (root / "fix.patch").write_bytes(patch)
            applied = subprocess.run(
                ["git", "apply", "--binary", "--whitespace=nowarn", "-p2", str(root / "fix.patch")],
                cwd=root / "check",
                capture_output=True,
            )
            same = applied.returncode == 0 and subprocess.run(
                ["diff", "-rq", str(root / "check"), str(root / "b")], capture_output=True
            ).returncode == 0
        return patch, same

    # --------------------------------------------------------------- generation
    def run(self) -> None:
        assets = self._asset_index()
        archives = self._archive_index()
        case_ids = self._case_ids()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        mismatches = []
        for case_id in case_ids:
            ok = self._generate_task(case_id, assets[case_id], archives)
            if ok is False:
                mismatches.append(case_id)
        print(f"Generated {len(case_ids)} task(s) in {self.output_dir}")
        if mismatches:
            print("WARNING: fix.patch did not reproduce the fixed tree exactly for: " + ", ".join(mismatches))

    def _task_name(self, case_id: str) -> str:
        name = _sanitize(case_id)
        return name if self.condition == DEFAULT_CONDITION else f"{name}-{self.condition}"

    def _generate_task(self, case_id: str, asset: dict[str, str], archives: dict) -> bool | None:
        task_name = self._task_name(case_id)
        task_dir = self.output_dir / task_name
        if task_dir.exists():
            if not self.overwrite:
                print(f"skip {task_name} (exists; use --overwrite)")
                return None
            shutil.rmtree(task_dir)
        shutil.copytree(TEMPLATE_DIR, task_dir)

        bench = self.benchmark_dir
        metadata = json.loads((bench / "benchmark" / "cases" / f"{case_id}.json").read_text(encoding="utf-8"))
        folder, field = CONDITIONS[self.condition]
        task_input = json.loads((bench / "benchmark" / "inputs" / folder / f"{case_id}.json").read_text(encoding="utf-8"))
        buggy = archives[(case_id, "buggy")]
        fixed = archives[(case_id, "fixed")]
        group = metadata.get("labels", {}).get("fault_group", "")
        keywords = ["mcp", "bug-repair"] + ([_sanitize(group)] if group else [])

        values = {
            "TASK_NAME": task_name,
            "CASE_ID": case_id,
            "CONDITION": self.condition,
            "REPOSITORY": task_input["repository"],
            "KEYWORDS": _toml_list(keywords),
            "PROBLEM_STATEMENT": task_input[field].strip(),
            "ASSET_URL": f"{RELEASE_DOWNLOAD}/{asset['asset_name']}",
            "ASSET_SHA256": asset["asset_sha256"],
            "BUGGY_SHA256": buggy["archive_sha256"],
            "FIXED_REVISION": fixed["revision"],
            "BENCHMARK_COMMIT": self.benchmark_commit,
        }
        values["VERIFIER_NETWORK"] = "public" if case_id in UV_WARMUPS else "no-network"
        values["VERIFIER_ENV"] = (
            f'\n[verifier.env]\nUV_EXCLUDE_NEWER = "{UV_FREEZE_DATE}"\n'
            if case_id == "case_0211_neo4j_fakeredis_startup" else ""
        )
        values["VERIFIER_WARMUP"] = _render(UV_WARMUPS.get(case_id, ""), values)
        values["BASE_AND_RUN"] = _base_and_run(
            (bench / "evaluator" / "cases" / case_id / "Dockerfile").read_text(encoding="utf-8")
        )

        for relative in (
            "task.toml",
            "instruction.md",
            "environment/Dockerfile",
            "solution/solve.sh",
            "tests/test.sh",
            "tests/Dockerfile",
        ):
            path = task_dir / relative
            path.write_text(_render(path.read_text(encoding="utf-8"), values), encoding="utf-8")
        for script in (task_dir / "solution" / "solve.sh", task_dir / "tests" / "test.sh"):
            script.chmod(0o755)

        patch, same = self._build_fix_patch(case_id, asset, buggy["archive_sha256"], fixed["archive_sha256"])
        (task_dir / "solution" / "fix.patch").write_bytes(patch)

        # Upstream evaluator, unchanged; Harbor mounts it only in the separate verifier sandbox.
        shutil.copytree(bench / "evaluator" / "shared", task_dir / "tests" / "shared")
        shutil.copytree(
            bench / "evaluator" / "cases" / case_id,
            task_dir / "tests" / "case",
            ignore=shutil.ignore_patterns("Dockerfile"),
        )
        return same
