"""Generate Linux tasks from the fixed OS-Omni v1 inventory.

Read Git objects rather than a modified worktree. Keep evaluation and reference
material out of the agent's build context.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import re
import shutil
import subprocess
import tempfile
from functools import cache
from pathlib import Path
from urllib.request import urlopen

import yaml

from .setup_cache import SETUP_REVISION, stage_inputs

UPSTREAM_URL = "https://github.com/OS-Copilot/OS-Omni.git"
UPSTREAM_REVISION = "7dbf4b63a8bc1ea6c68f154caceb3ace5aa5ade1"
TEMPLATE = Path(__file__).parent / "task-template"
ORACLES = Path(__file__).parent / "oracles"
ORACLE_SUPPORT = Path(__file__).parent / "oracle_support"
OFFICE_INITIALIZER = "initializers.linux.office_setup:LinuxOfficeSetupInitializer"
DELTACHAT_INITIALIZER = "initializers.linux.deltachat:DeltaChatInitializer"
DELTACHAT_SEED_REVISION = "a83222a1298936362d0714f21f7a6877ce7e3912"
BIBTEX_REVISION = "6d4490de0544787693fe849b5215181bf19bda5c"
BIBTEX_SHA256 = "2a99c1591f62ed3c52f85343ed6234d0318f458ab173efd2ef18549bd6ae7680"
BIBTEX_URL = (
    f"https://raw.githubusercontent.com/zotero/translators/{BIBTEX_REVISION}/BibTeX.js"
)
# The pinned v1 specs point at mutable Hugging Face resolve/main URLs.
COMPARISON_SHA256 = {
    "linux.calc.demographic_profile_pivots": "8a32d39129088ab172e7275193a51880d8241157041d10c71f3cf656a49fae93",
    "linux.calc.freeze_header_range": "237bd011f931fd8767adb664cb8932ca52ceb0c46ef2f808ec9340014ef80552",
    "linux.impress.create_six_image_slides": "eef477faec48e2c9067092410d0f3560dccdd7f3509cc0fd5211a330f0ef08cc",
    "linux.impress.set_green_background": "b488a14a43ee197b35d66dd4ec9e825dcfd0ab314849b548d00d1c8b92f7b0aa",
}
REFERENCE_SUPPORT = {
    "linux-cross-app-thunderbird-calendar-checkout-coffee-followup-hard": "calendar_dual",
    "linux-cross-app-thunderbird-calendar-dual-item-checkout-two-events-hard": "calendar_dual",
    "linux-cross-app-zotero-calc-author-stats-hard": "zotero",
    "linux-cross-app-zotero-impress-bibliography-slide-hard": "zotero",
    "linux-cross-app-zotero-subcollection-tags-notes-hard": "zotero",
    "linux-deltachat-coordination-roundup": "deltachat",
    "linux-deltachat-end-of-day-wrap": "deltachat",
    "linux-deltachat-support-escalation": "deltachat",
    "linux-thunderbird-calendar-5-5-goal5-ubuntu1": "calendar_goal5",
}


@cache
def zotero_bibtex() -> bytes:
    with urlopen(BIBTEX_URL, timeout=30) as response:
        source = response.read()
    if hashlib.sha256(source).hexdigest() != BIBTEX_SHA256:
        raise ValueError("Zotero BibTeX translator did not match its pinned SHA-256")
    return source


def split_task_inputs(task: dict) -> tuple[dict, list[dict]]:
    """Move Office comparison files out of the task setup visible to the agent."""
    public = {
        key: task[key]
        for key in ("task_id", "platform", "instruction", "init", "limits")
        if key in task
    }
    init = public.get("init") or {}
    if init.get("initializer_id") == DELTACHAT_INITIALIZER:
        # Keep the offline fixture separate from any previous live-relay cache.
        public["init"] = {
            **init,
            "params": {
                **(init.get("params") or {}),
                "cache_archive": "/tmp/os-omni-deltachat-offline.tar.gz",
            },
        }
    expected = (task.get("evaluation") or {}).get("params", {}).get("expected_path")
    if not expected:
        return public, []
    if init.get("initializer_id") != OFFICE_INITIALIZER:
        raise ValueError(f"Unsupported comparison initializer: {task['task_id']}")

    params = init.get("params") or {}
    downloads = params.get("seed_downloads") or []
    fixtures = [item for item in downloads if item.get("path") == expected]
    if not fixtures:
        raise ValueError(f"Missing comparison fixture: {task['task_id']}")
    if (
        len(fixtures) != 1
        or not fixtures[0].get("url")
        or fixtures[0].get("host_path")
        or fixtures[0].get("local_path")
    ):
        raise ValueError(
            f"Expected one URL-backed comparison fixture: {task['task_id']}"
        )
    opened = params.get("open_documents_after_download") or []
    if expected in ([opened] if isinstance(opened, str) else opened):
        raise ValueError(
            f"Comparison fixture is also opened during setup: {task['task_id']}"
        )
    public["init"] = {
        **init,
        "params": {
            **params,
            "seed_downloads": [
                item for item in downloads if item.get("path") != expected
            ],
        },
    }
    return public, fixtures


def task_slug(task_id: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", task_id.lower()).strip("-")
    if not slug:
        raise ValueError(f"Invalid upstream task ID: {task_id!r}")
    return slug


def git_bytes(repo: Path, *args: str) -> bytes:
    return subprocess.run(
        ["git", "-C", str(repo), *args], check=True, capture_output=True
    ).stdout


class OSOmniAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        *,
        source_dir: Path | None = None,
        split: str = "linux",
        oracle_dir: Path | None = None,
        require_oracles: bool = False,
        setup_cache_dir: Path | None = None,
    ):
        self.output_dir = Path(output_dir).resolve()
        self.source_dir = Path(source_dir).resolve() if source_dir else None
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.split = split
        self.oracle_dir = Path(oracle_dir).resolve() if oracle_dir else None
        self.require_oracles = require_oracles
        self.setup_cache_dir = setup_cache_dir
        if limit is not None and limit < 1:
            raise ValueError("--limit must be positive")
        if split not in {"linux", "parity"}:
            raise ValueError(
                "Only linux and the provisional parity split are implemented"
            )

    def _source(self) -> Path:
        repo = self.source_dir
        if repo is None:
            repo = Path.home() / ".cache/harbor-adapters/os-omni" / UPSTREAM_REVISION
            if not (repo / ".git").exists():
                repo.parent.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    [
                        "git",
                        "clone",
                        "--no-checkout",
                        "--depth",
                        "1",
                        UPSTREAM_URL,
                        str(repo),
                    ],
                    check=True,
                )
            try:
                git_bytes(repo, "cat-file", "-e", f"{UPSTREAM_REVISION}^{{commit}}")
            except subprocess.CalledProcessError:
                subprocess.run(
                    [
                        "git",
                        "-C",
                        str(repo),
                        "fetch",
                        "--depth",
                        "1",
                        "origin",
                        UPSTREAM_REVISION,
                    ],
                    check=True,
                )
        git_bytes(repo, "cat-file", "-e", f"{UPSTREAM_REVISION}^{{commit}}")
        return repo

    def _read(self, repo: Path, path: str) -> bytes:
        return git_bytes(repo, "show", f"{UPSTREAM_REVISION}:{path}")

    def _select(self, repo: Path) -> list[dict]:
        manifest = json.loads(self._read(repo, "tasks/v1/manifest.json"))
        if (
            manifest.get("release") != "v1"
            or len(manifest["tasks"]) != manifest["task_count"]
        ):
            raise ValueError("Invalid OS-Omni v1 manifest")
        entries = sorted(
            (e for e in manifest["tasks"] if e["track"] == "linux"),
            key=lambda e: e["task_id"],
        )
        if len({e["task_id"] for e in entries}) != len(entries):
            raise ValueError("Duplicate task IDs in upstream manifest")
        slugs = [task_slug(e["task_id"]) for e in entries]
        if len(set(slugs)) != len(slugs):
            raise ValueError("Task IDs collide after sanitization")
        if self.split == "parity":
            # Provisional 5/48 subset; not an approved parity experiment plan.
            entries = sorted(
                entries, key=lambda e: hashlib.sha256(e["task_id"].encode()).hexdigest()
            )[:5]
            entries.sort(key=lambda e: e["task_id"])
        if self.task_ids:
            requested = set(self.task_ids)
            known = {e["task_id"] for e in entries} | {
                task_slug(e["task_id"]) for e in entries
            }
            if requested - known:
                raise ValueError(
                    f"Unknown task IDs in selected split: {sorted(requested - known)}"
                )
            entries = [
                e
                for e in entries
                if e["task_id"] in requested or task_slug(e["task_id"]) in requested
            ]
        return entries[: self.limit] if self.limit is not None else entries

    def _oracle(self, slug: str) -> Path | None:
        if self.oracle_dir and (self.oracle_dir / f"{slug}.py").is_file():
            return self.oracle_dir / f"{slug}.py"
        built_in = ORACLES / f"{slug}.py"
        return built_in if built_in.is_file() else None

    def run(self) -> dict:
        repo = self._source()
        entries = self._select(repo)
        missing = [
            e["task_id"]
            for e in entries
            if self._oracle(task_slug(e["task_id"])) is None
        ]
        if self.require_oracles and missing:
            raise ValueError(
                f"Reference scripts missing for {len(missing)} tasks: {missing}"
            )
        selected = {task_slug(entry["task_id"]) for entry in entries}
        if self.output_dir.is_dir():
            extra = sorted(
                path.name
                for path in self.output_dir.iterdir()
                if path.name not in selected and (path / "task.toml").is_file()
            )
            if extra:
                raise FileExistsError(
                    f"{self.output_dir} contains {len(extra)} tasks outside the requested selection; "
                    "use a separate --output-dir for this selection"
                )
        for entry in entries:
            dest = self.output_dir / task_slug(entry["task_id"])
            if dest.is_symlink() or (
                dest.exists() and (not dest.is_dir() or not self.overwrite)
            ):
                raise FileExistsError(
                    f"Refusing to replace {dest}; use --overwrite for existing task directories"
                )
        evaluators = gzip.compress(
            git_bytes(repo, "archive", UPSTREAM_REVISION, "evaluators"), mtime=0
        )
        license_text = self._read(repo, "LICENSE")
        rows = []
        self.output_dir.mkdir(parents=True, exist_ok=True)
        for entry in entries:
            slug = task_slug(entry["task_id"])
            raw = self._read(repo, entry["task_path"])
            task = yaml.safe_load(raw)
            if task["task_id"] != entry["task_id"] or task["platform"] != "linux":
                raise ValueError(f"Task does not match manifest: {entry['task_path']}")
            oracle = self._oracle(slug)
            with tempfile.TemporaryDirectory(
                prefix=".os-omni-", dir=self.output_dir
            ) as tmp:
                staged = Path(tmp) / slug
                shutil.copytree(
                    TEMPLATE,
                    staged,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
                self._render(staged, entry, task, raw, evaluators, oracle)
                (staged / "tests/LICENSE").write_bytes(license_text)
                dest = self.output_dir / slug
                if dest.exists():
                    shutil.rmtree(dest)
                staged.rename(dest)
            rows.append(
                {
                    "task_id": task["task_id"],
                    "directory": slug,
                    "oracle_available": oracle is not None,
                }
            )
        report = {
            "adapter_name": "os-omni",
            "upstream_repo": UPSTREAM_URL,
            "upstream_revision": UPSTREAM_REVISION,
            "release": "v1",
            "split": self.split,
            "generated_tasks": len(rows),
            "oracle_available": len(rows) - len(missing),
            "tasks": rows,
        }
        (self.output_dir / "generation_report.json").write_text(
            json.dumps(report, indent=2) + "\n"
        )
        return report

    def _render(self, dest, entry, task, raw, evaluators, oracle):
        limits = task["limits"]
        timeout = float(limits["max_steps"]) * float(
            limits.get("step_timeout_seconds") or 180
        )
        if timeout <= 0:
            raise ValueError(f"Invalid task budget: {task['task_id']}")
        substitutions = {
            "@@SLUG@@": task_slug(task["task_id"]),
            "@@REVISION@@": UPSTREAM_REVISION,
            "@@DIFFICULTY@@": json.dumps(
                task.get("metadata", {}).get("difficulty", "hard")
            ),
            "@@MAX_STEPS@@": str(limits["max_steps"]),
            "@@AGENT_TIMEOUT@@": str(timeout),
        }
        for path in dest.rglob("*"):
            if path.is_file():
                text = path.read_text()
                for key, value in substitutions.items():
                    text = text.replace(key, value)
                path.write_text(text)
                if path.suffix == ".sh":
                    path.chmod(0o755)
        (dest / "instruction.md").write_text(task["instruction"])
        public, fixtures = split_task_inputs(task)
        cached = (
            stage_inputs(public, dest / "environment", self.setup_cache_dir)
            if self.setup_cache_dir
            else {}
        )
        (dest / "environment/task.json").write_text(json.dumps(public, indent=2) + "\n")
        (dest / "tests/task.yaml").write_bytes(raw)
        (dest / "tests/upstream-evaluators.tar.gz").write_bytes(evaluators)
        provenance = {
            "repo": UPSTREAM_URL,
            "revision": UPSTREAM_REVISION,
            "license": "Apache-2.0",
            "license_file": "tests/LICENSE",
            "task_path": entry["task_path"],
            "release": "v1",
            "instruction_modified": False,
            "redistributed": {
                "tests/task.yaml": entry["task_path"],
                "tests/upstream-evaluators.tar.gz": "evaluators/",
            },
        }
        if fixtures:
            fixture = fixtures[0]
            name = "expected" + Path(fixture["path"]).suffix
            with urlopen(fixture["url"], timeout=60) as response:
                data = response.read()
            if hashlib.sha256(data).hexdigest() != COMPARISON_SHA256[task["task_id"]]:
                raise ValueError(
                    f"Comparison fixture did not match its pinned SHA-256: {task['task_id']}"
                )
            (dest / "tests" / name).write_bytes(data)
            provenance["comparison_fixture"] = {
                "file": f"tests/{name}",
                "url": fixture["url"],
                "sha256": COMPARISON_SHA256[task["task_id"]],
            }
        if (public.get("init") or {}).get("initializer_id") == DELTACHAT_INITIALIZER:
            seed = "deltachat_guest_seed.py"
            shutil.copyfile(ORACLE_SUPPORT / seed, dest / "environment" / seed)
            with (dest / "environment/Dockerfile").open("a") as dockerfile:
                dockerfile.write(
                    f"COPY {seed} /opt/os-omni/initializers/linux/{seed}\n"
                )
            provenance["initializer_fixture"] = {
                "revision": DELTACHAT_SEED_REVISION,
                "path": f"initializers/linux/{seed}",
                "modified": "Offline pseudo transports and incoming fixture messages instead of the live mail relay.",
                "sha256": hashlib.sha256(
                    (dest / "environment" / seed).read_bytes()
                ).hexdigest(),
            }
        if oracle:
            shutil.copyfile(oracle, dest / "solution/reference.py")
            support = REFERENCE_SUPPORT.get(task_slug(task["task_id"]))
            if support and oracle.parent == ORACLES:
                shutil.copytree(
                    ORACLE_SUPPORT / support,
                    dest / "solution",
                    dirs_exist_ok=True,
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
                )
                if support == "zotero":
                    (dest / "solution/BibTeX.js").write_bytes(zotero_bibtex())
                    provenance["translator"] = {
                        "file": "solution/BibTeX.js",
                        "url": BIBTEX_URL,
                        "sha256": BIBTEX_SHA256,
                        "license": "AGPL-3.0-or-later",
                        "license_file": "solution/AGPL-3.0-or-later.txt",
                    }
        if cached:
            provenance["setup_cache"] = {"revision": SETUP_REVISION, "sha256": cached}
        (dest / "tests/provenance.json").write_text(
            json.dumps(provenance, indent=2) + "\n"
        )
