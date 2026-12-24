"""Generate Harbor tasks from the Explicit Edit Benchmark.

The upstream TypeScript generator (`explicitEditTasks()` in
src/suites/explicit-edit/fixtures.ts) is the single source of truth. This adapter
checks out upstream at a pinned commit, serializes the task matrix with
`export_tasks.mjs`, and writes one Harbor task directory per upstream task. Prompts,
fixtures, and scoring are not modified; all files are written as raw UTF-8 bytes so
CRLF and missing-final-newline fixtures stay byte-exact.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Iterator

UPSTREAM_REPO = "https://github.com/alexshpunt/explicit-edit-benchmark.git"
UPSTREAM_COMMIT = "6d2769d2fbb547627b6f232541ff82ddfe81680c"

PACKAGE_DIR = Path(__file__).resolve().parent
TEMPLATE_DIR = PACKAGE_DIR / "task-template"
EXPORT_SCRIPT = PACKAGE_DIR / "export_tasks.mjs"
# Frozen parity subset, in upstream --task-manifest format (version 1).
PARITY_MANIFEST = PACKAGE_DIR / "parity_tasks.json"
SPLITS = ("full", "parity")
# Staging dirs for atomic task writes; never a valid task ID (IDs are [a-z0-9-]).
TMP_PREFIX = ".tmp-"
# Written into each staging dir with the owning process ID, so a later run only
# cleans up staging dirs this adapter created and whose process is gone.
STAGING_MARKER = ".explicit-edit-staging"
OLD_SUFFIX = ".old"


def _run(cmd: list[str], cwd: Path | None = None) -> str:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(cmd)}\n{result.stderr}")
    return result.stdout


def _safe_relative(path: str) -> PurePosixPath:
    rel = PurePosixPath(path)
    # Reject anything PurePosixPath would normalize (e.g. "a//b", "./a"), so the
    # written path always equals the upstream key the verifier compares against.
    if rel.is_absolute() or rel.as_posix() != path or ".." in rel.parts:
        raise ValueError(f"Unsafe fixture path: {path!r}")
    return rel


def _pid_alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def _tree_bytes(root: Path) -> dict[str, bytes | None] | None:
    """Relative path -> bytes for every regular file (None marks a directory).

    Returns None when the tree holds anything else (symlink, FIFO, ...), which
    never matches a generated task.
    """
    if not stat.S_ISDIR(os.lstat(root).st_mode):
        return None
    out: dict[str, bytes | None] = {}
    for dirpath, dirs, names in os.walk(root, onerror=_reraise):
        for name in dirs + names:
            path = Path(dirpath) / name
            mode = os.lstat(path).st_mode
            rel = path.relative_to(root).as_posix()
            if stat.S_ISDIR(mode):
                out[rel] = None
            elif stat.S_ISREG(mode):
                out[rel] = path.read_bytes()
            else:
                return None
    return out


def _reraise(error: OSError) -> None:
    raise error


def _git_status(checkout: Path) -> list[tuple[str, str]]:
    """(XY status, path) pairs from NUL-separated porcelain output (no path quoting)."""
    out = _run(["git", "status", "--porcelain=v1", "-z", "--untracked-files=all"], cwd=checkout)
    tokens = out.split("\0")
    entries, i = [], 0
    while i < len(tokens):
        token = tokens[i]
        i += 1
        if not token:
            continue
        status, path = token[:2], token[3:]
        if status[0] in "RC":
            i += 1  # the next token is the rename/copy source
        entries.append((status, path))
    return entries


def _write_tree(root: Path, files: dict[str, str]) -> None:
    for name, content in files.items():
        target = root.joinpath(*_safe_relative(name).parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(content.encode("utf-8"))


class ExplicitEditAdapter:
    def __init__(
        self,
        output_dir: Path,
        limit: int | None = None,
        overwrite: bool = False,
        task_ids: list[str] | None = None,
        upstream_dir: Path | None = None,
        allow_unpinned_upstream: bool = False,
        split: str = "full",
        **kwargs,
    ):
        """
        Args:
            output_dir: Directory to write the generated tasks to.
            limit: Generate at most this many tasks (after --task-ids filtering).
            overwrite: Replace task directories that already exist.
            task_ids: Only generate these upstream task IDs.
            upstream_dir: Existing upstream checkout with `node_modules` installed.
                If omitted, upstream is cloned at UPSTREAM_COMMIT into a temp dir.
            allow_unpinned_upstream: Generate from an upstream_dir that is not at
                UPSTREAM_COMMIT or has local changes (warns instead of failing).
            split: "full" (all 226 tasks) or "parity" (the frozen subset in
                parity_tasks.json, checked against each task's fixtureSha256).
        """
        self.output_dir = Path(output_dir)
        self.limit = limit
        self.overwrite = overwrite
        self.task_ids = task_ids
        self.upstream_dir = Path(upstream_dir).resolve() if upstream_dir else None
        self.allow_unpinned_upstream = allow_unpinned_upstream
        if split not in SPLITS:
            raise ValueError(f"Unknown split {split!r}; expected one of {SPLITS}")
        self.split = split

    # ------------------------------------------------------------------ upstream

    def _check_local_upstream(self, checkout: Path) -> None:
        """Refuse a local checkout that could generate different fixtures.

        Fails when the path is not the root of its git repository, when HEAD is
        not UPSTREAM_COMMIT, when any tracked file is modified, or when untracked
        files sit where they could change generation (src/, and package manifests
        or tsconfig at the root). node_modules and .DS_Store are ignored.
        With allow_unpinned_upstream the checks only warn and the actual revision
        is printed, so the deviation is on record.
        """
        problems = []
        toplevel = Path(_run(["git", "rev-parse", "--show-toplevel"], cwd=checkout).strip()).resolve()
        if toplevel != checkout.resolve():
            problems.append(f"{checkout} is not the repository root ({toplevel})")
        head = _run(["git", "rev-parse", "HEAD"], cwd=checkout).strip()
        if head != UPSTREAM_COMMIT:
            problems.append(f"HEAD is {head}, adapter is pinned to {UPSTREAM_COMMIT}")
        entries = _git_status(checkout)
        tracked = [path for status, path in entries if status not in ("??", "!!")]
        if tracked:
            problems.append("tracked files are modified: " + ", ".join(tracked[:10]))
        relevant = []
        for status, path in entries:
            if status != "??":
                continue
            parts = PurePosixPath(path).parts
            if not parts or parts[0] == "node_modules" or parts[-1] == ".DS_Store":
                continue
            if parts[0] == "src" or (len(parts) == 1 and parts[0].startswith(("package", "tsconfig"))):
                relevant.append(path)
        if relevant:
            problems.append("untracked files may affect generation: " + ", ".join(relevant[:10]))
        if not problems:
            return
        message = f"Local upstream checkout {checkout} is not the pinned source:\n  - " + "\n  - ".join(problems)
        if not self.allow_unpinned_upstream:
            raise RuntimeError(message + "\nUse the default clone, or pass --allow-unpinned-upstream to override.")
        print(f"WARNING: {message}\nGenerating from upstream revision {head} anyway.", file=sys.stderr)

    @contextmanager
    def _upstream_checkout(self) -> Iterator[Path]:
        if self.upstream_dir is not None:
            self._check_local_upstream(self.upstream_dir)
            yield self.upstream_dir
            return
        with tempfile.TemporaryDirectory(prefix="explicit-edit-upstream-") as tmp:
            checkout = Path(tmp) / "explicit-edit-benchmark"
            print(f"Cloning {UPSTREAM_REPO} @ {UPSTREAM_COMMIT[:7]} ...", file=sys.stderr)
            _run(["git", "clone", "--quiet", UPSTREAM_REPO, str(checkout)])
            _run(["git", "checkout", "--quiet", UPSTREAM_COMMIT], cwd=checkout)
            print("Installing upstream npm dependencies ...", file=sys.stderr)
            _run(["npm", "ci", "--omit=dev", "--ignore-scripts", "--no-audit", "--no-fund"], cwd=checkout)
            yield checkout

    def load_tasks(self) -> list[dict]:
        with self._upstream_checkout() as checkout:
            out = _run(["node", "--import", "tsx", str(EXPORT_SCRIPT), str(checkout)], cwd=checkout)
        tasks = json.loads(out)
        if self.split == "parity":
            tasks = self._select_parity(tasks)
        if self.task_ids:
            known = {t["id"] for t in tasks}
            unknown = sorted(set(self.task_ids) - known)
            if unknown:
                raise ValueError(f"Unknown task IDs: {', '.join(unknown)}")
            wanted = set(self.task_ids)
            tasks = [t for t in tasks if t["id"] in wanted]
        if self.limit is not None:
            tasks = tasks[: self.limit]
        return tasks

    @staticmethod
    def _select_parity(tasks: list[dict]) -> list[dict]:
        """Same check as upstream selectedTasks(): every entry must exist, be unique,
        and still have the frozen fixtureSha256, so both sides run identical bytes."""
        try:
            selection = json.loads(PARITY_MANIFEST.read_text())
            if selection.get("version") != 1 or not isinstance(selection.get("included"), list):
                raise ValueError
            entries = [(entry["id"], entry["fixtureSha256"]) for entry in selection["included"]]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            raise ValueError(f"Invalid parity manifest: {PARITY_MANIFEST}") from error
        index = {t["id"]: t for t in tasks}
        selected, seen = [], set()
        for task_id, sha in entries:
            task = index.get(task_id)
            if task is None or task_id in seen or task["fixtureSha256"] != sha:
                raise ValueError(f"Parity manifest entry is unknown, duplicated, or changed: {task_id}")
            seen.add(task_id)
            selected.append(task)
        return selected

    # ------------------------------------------------------------------ writing

    def _render_task_toml(self, task: dict) -> str:
        text = (TEMPLATE_DIR / "task.toml").read_text()
        keywords = ["explicit-edit", "file-editing", task["category"], task["language"], task["variant"]]
        replacements = {
            "{{TASK_ID}}": task["id"],
            "{{KEYWORDS}}": json.dumps(list(dict.fromkeys(keywords))),
            "{{CATEGORY}}": task["category"],
            "{{LANGUAGE}}": task["language"],
            "{{VARIANT}}": task["variant"],
            "{{SCALE}}": str(int(task["scale"])),
            "{{SCALE_UNIT}}": task["scaleUnit"],
            "{{FIXTURE_SHA256}}": task["fixtureSha256"],
            "{{UPSTREAM_COMMIT}}": UPSTREAM_COMMIT,
        }
        for key, value in replacements.items():
            text = text.replace(key, value)
        return text

    def _build_task(self, task: dict, task_dir: Path) -> None:
        shutil.copytree(TEMPLATE_DIR, task_dir, ignore=shutil.ignore_patterns("__pycache__", ".DS_Store"))
        (task_dir / "task.toml").write_text(self._render_task_toml(task))
        # Byte-for-byte upstream prompt, no trailing newline added.
        (task_dir / "instruction.md").write_bytes(task["prompt"].encode("utf-8"))
        _write_tree(task_dir / "environment" / "workspace", task["input"])
        _write_tree(task_dir / "solution" / "expected", task["expected"])
        _write_tree(task_dir / "tests" / "expected", task["expected"])
        # Lets the verifier tell a damaged fixture (infrastructure error) from an
        # agent mistake. Lives outside tests/expected so it is never compared.
        manifest = {
            _safe_relative(name).as_posix(): hashlib.sha256(content.encode("utf-8")).hexdigest()
            for name, content in sorted(task["expected"].items())
        }
        (task_dir / "tests" / "expected_manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")

    @contextmanager
    def _staged(self, task: dict) -> Iterator[Path]:
        """Build the task in a marked temp dir under output_dir; yields the built dir."""
        task_id = task["id"]
        if set(task["input"]) != set(task["expected"]):
            raise ValueError(f"{task_id}: input and expected file sets differ")
        self.output_dir.mkdir(parents=True, exist_ok=True)
        staging = Path(tempfile.mkdtemp(prefix=f"{TMP_PREFIX}{task_id}-", dir=self.output_dir))
        try:
            (staging / STAGING_MARKER).write_text(f"{os.getpid()}\n")
            self._build_task(task, staging / task_id)
            yield staging / task_id
        finally:
            shutil.rmtree(staging, ignore_errors=True)

    def write_task(self, task: dict) -> Path:
        """Build the task in a sibling temp dir, then move it into place.

        An interrupted run never leaves a half-written task under its final name,
        so a later run without --overwrite cannot mistake it for a finished one.
        The previous version is moved aside first and put back if the new one is
        not in place (any exception, including KeyboardInterrupt); if the process
        dies between the two renames, the next run() restores it from staging.
        """
        task_id = task["id"]
        task_dir = self.output_dir / task_id
        with self._staged(task) as built:
            old = built.parent / f"{task_id}{OLD_SUFFIX}"
            moved_old = False
            try:
                if os.path.lexists(task_dir):
                    os.replace(task_dir, old)
                    moved_old = True
                os.replace(built, task_dir)
            finally:
                if moved_old and not os.path.lexists(task_dir):
                    os.replace(old, task_dir)  # keep the previous version
        return task_dir

    def _matches_generated(self, task: dict) -> bool:
        """Whether the existing task dir is byte-identical to a fresh build."""
        with self._staged(task) as built:
            return _tree_bytes(self.output_dir / task["id"]) == _tree_bytes(built)

    def _recover_staging(self) -> None:
        """Clean up staging dirs left by dead runs, restoring any moved-aside task."""
        for staging in self.output_dir.glob(f"{TMP_PREFIX}*"):
            marker = staging / STAGING_MARKER
            if not staging.is_dir() or staging.is_symlink() or not marker.is_file():
                continue  # not ours
            try:
                pid = int(marker.read_text().strip())
            except ValueError:
                pid = 0
            if pid and _pid_alive(pid):
                continue  # another generation run is still using it
            for old in staging.glob(f"*{OLD_SUFFIX}"):
                task_dir = self.output_dir / old.name[: -len(OLD_SUFFIX)]
                if not os.path.lexists(task_dir):
                    os.replace(old, task_dir)
                    print(f"Restored {task_dir.name} from an interrupted run", file=sys.stderr)
            shutil.rmtree(staging, ignore_errors=True)

    def run(self) -> None:
        tasks = self.load_tasks()
        self.output_dir.mkdir(parents=True, exist_ok=True)
        self._recover_staging()
        written = skipped = 0
        stale = []
        for task in tasks:
            if os.path.lexists(self.output_dir / task["id"]) and not self.overwrite:
                if self._matches_generated(task):
                    skipped += 1
                else:
                    stale.append(task["id"])
                continue
            self.write_task(task)
            written += 1
        print(
            f"Wrote {written} task(s), kept {skipped} identical existing, to {self.output_dir}",
            file=sys.stderr,
        )
        if stale:
            raise RuntimeError(
                f"{len(stale)} existing task dir(s) differ from what this adapter generates "
                f"(for example {', '.join(stale[:5])}); rerun with --overwrite to replace them"
            )
