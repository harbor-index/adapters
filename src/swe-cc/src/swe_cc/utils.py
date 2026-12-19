"""Utilities for SWE-CC Harbor task generation."""

from __future__ import annotations

import hashlib
import random
import re
import shlex
import tarfile
import tempfile
import urllib.request
from collections import defaultdict
from pathlib import Path
from textwrap import dedent
from typing import Any

from swebench.harness.constants import LATEST, MAP_REPO_VERSION_TO_SPECS
from swebench.harness.test_spec.python import get_test_directives

SWE_CC_REPO = "dangtruong01/swe-cc-arxiv"
SWE_CC_COMMIT = "02ee1f3c8db8768ab745ba6944de08cc3cadfee6"
SWE_CC_ARCHIVE_URL = (
    f"https://github.com/{SWE_CC_REPO}/archive/{SWE_CC_COMMIT}.tar.gz"
)

PROJECTS: dict[str, str] = {
    "astropy": "astropy",
    "django": "django",
    "matplotlib": "matplotlib",
    "mwaskom": "seaborn",
    "pallets": "flask",
    "psf": "requests",
    "pydata": "xarray",
    "pylint-dev": "pylint",
    "pytest-dev": "pytest",
    "scikit-learn": "scikit-learn",
    "sphinx-doc": "sphinx",
    "sympy": "sympy",
}
PROJECT_SLUGS: dict[str, str] = {name: slug for slug, name in PROJECTS.items()}
SETTING_TO_CONDITION: dict[str, str] = {
    "native": "naive",
    "consolidated": "guided",
}


def project_to_slug(project: str) -> str:
    """Resolve a paper project name or SWE-bench prefix to its internal slug."""
    if project in PROJECTS:
        return project
    if project in PROJECT_SLUGS:
        return PROJECT_SLUGS[project]
    raise ValueError(f"Unknown SWE-CC project {project!r}")


def read_text(path: Path) -> str:
    """Read UTF-8 text from a template path."""
    if not path.exists():
        raise FileNotFoundError(f"Template not found: {path}")
    return path.read_text(encoding="utf-8")


def render_literal(template_text: str, **repls: str) -> str:
    """Replace exact `{key}` placeholders without interpreting unrelated braces."""
    out = template_text
    for key, val in repls.items():
        out = out.replace("{" + key + "}", val)
    return out


def sanitize_task_name(value: str) -> str:
    """Normalize an identifier into a Harbor registry-safe lowercase slug."""
    slug = re.sub(r"[^a-z0-9._-]+", "-", value.lower())
    slug = re.sub(r"-{2,}", "-", slug).strip("-")
    return slug


def ensure_swe_cc_checkout(
    swe_cc_path: Path | None = None,
    cache_dir: Path | None = None,
    commit: str = SWE_CC_COMMIT,
) -> Path:
    """Return a local directory containing the pinned SWE-CC upstream repository."""
    if swe_cc_path is not None:
        resolved = Path(swe_cc_path).expanduser().resolve()
        if not (resolved / "data" / "tasks.jsonl").is_file():
            raise FileNotFoundError(
                f"Expected data/tasks.jsonl under --swe-cc-path={resolved}"
            )
        return resolved

    cache_root = Path(cache_dir or (Path.home() / ".cache" / "harbor-swe-cc"))
    target_dir = cache_root / f"swe-cc-arxiv-{commit}"
    if (target_dir / "data" / "tasks.jsonl").is_file():
        return target_dir

    cache_root.mkdir(parents=True, exist_ok=True)
    archive_url = f"https://github.com/{SWE_CC_REPO}/archive/{commit}.tar.gz"
    with tempfile.TemporaryDirectory(dir=cache_root) as tmp:
        tmp_path = Path(tmp)
        tar_path = tmp_path / "swe-cc.tar.gz"
        urllib.request.urlretrieve(archive_url, tar_path)
        extract_dir = tmp_path / "extracted"
        extract_dir.mkdir()
        with tarfile.open(tar_path, "r:gz") as tf:
            tf.extractall(extract_dir, filter="data")
        roots = [p for p in extract_dir.iterdir() if p.is_dir()]
        if len(roots) != 1:
            raise RuntimeError(f"Unexpected archive layout from {archive_url}")
        if target_dir.exists():
            return target_dir
        roots[0].rename(target_dir)

    return target_dir


def verify_sha256(path: Path, expected_sha256: str) -> None:
    """Verify a rules file checksum against upstream data/tasks.jsonl."""
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    if expected_sha256 and digest != expected_sha256:
        raise ValueError(
            f"SHA-256 mismatch for {path}: expected {expected_sha256}, got {digest}"
        )


def select_stratified_parity_ids(
    tasks: list[dict[str, Any]],
    parity_size: int = 30,
    seed: int = 0,
) -> list[str]:
    """Deterministically sample a project-stratified subset covering all 12 projects."""
    if parity_size <= 0:
        return []
    if parity_size >= len(tasks):
        return sorted(t["instance_id"] for t in tasks)

    by_project: dict[str, list[str]] = defaultdict(list)
    for t in tasks:
        by_project[t["project"]].append(t["instance_id"])
    for proj in by_project:
        by_project[proj].sort()

    projects = sorted(by_project)
    total = len(tasks)

    # Guarantee at least 1 task per project when parity_size >= number of projects.
    counts: dict[str, int] = {}
    if parity_size >= len(projects):
        for proj in projects:
            counts[proj] = 1
        remaining = parity_size - len(projects)
    else:
        for proj in projects:
            counts[proj] = 0
        remaining = parity_size

    # Distribute remaining slots proportionally by project size (largest-remainder method).
    if remaining > 0:
        capacities = {proj: len(by_project[proj]) - counts[proj] for proj in projects}
        cap_total = sum(capacities.values())
        if cap_total > 0:
            exact = {
                proj: remaining * capacities[proj] / cap_total for proj in projects
            }
            for proj in projects:
                add = min(capacities[proj], int(exact[proj]))
                counts[proj] += add
                remaining -= add
            remainders = sorted(
                projects,
                key=lambda p: (-(exact[p] - int(exact[p])), -capacities[p], p),
            )
            idx = 0
            while remaining > 0 and idx < len(remainders) * 4:
                proj = remainders[idx % len(remainders)]
                if counts[proj] < len(by_project[proj]):
                    counts[proj] += 1
                    remaining -= 1
                idx += 1

    rng = random.Random(seed)
    selected: list[str] = []
    for proj in projects:
        k = counts[proj]
        if k <= 0:
            continue
        pool = list(by_project[proj])
        rng.shuffle(pool)
        selected.extend(sorted(pool[:k]))

    return sorted(selected)


def _extract_patch_paths(test_patch: str) -> tuple[list[str], list[str]]:
    """Return tracked pre-image paths and all file paths touched by a unified diff."""
    preimage_paths = [
        path
        for path in re.findall(r"^--- a/(.*)$", test_patch, re.MULTILINE)
        if path != "/dev/null"
    ]
    postimage_paths = [
        path
        for path in re.findall(r"^\+\+\+ b/(.*)$", test_patch, re.MULTILINE)
        if path != "/dev/null"
    ]
    tracked_paths = list(dict.fromkeys(preimage_paths))
    all_paths = list(dict.fromkeys(preimage_paths + postimage_paths))
    return tracked_paths, all_paths


def get_image_name(sample: dict[str, Any]) -> str:
    """Resolve the x86_64 SWE-bench Verified Docker image name for one instance.

    Matches `swebench.harness.test_spec.test_spec.TestSpec.instance_image_key`
    with `namespace="swebench"` and `arch="x86_64"` without triggering per-instance
    GitHub network fetches during task generation.
    """
    instance_id = str(sample["instance_id"]).lower()
    return f"swebench/sweb.eval.x86_64.{instance_id}:{LATEST}".replace("__", "_1776_")


def get_test_commands(
    test_patch: str, repo: str, version: str, base_commit: str
) -> str:
    """Build the SWE-bench functional evaluation bash block for one instance.

    Handles files potentially staged by `harness/collect.sh` (`git add -A`) by
    untracking/removing any test-patch file that did not exist at `base_commit`
    before applying `test_patch`.
    """
    conda_env = "testbed"
    repo_directory = "/testbed"

    specs = MAP_REPO_VERSION_TO_SPECS[repo][version]
    test_command = specs["test_cmd"]
    repo_specific_setup_command = specs.get("eval_commands", [])
    repo_specific_install_command = specs.get("install", "")
    if repo == "scikit-learn/scikit-learn":
        repo_specific_install_command = ""

    test_patch_files, test_patch_cleanup_files = _extract_patch_paths(test_patch)
    quoted_test_patch_files = " ".join(shlex.quote(path) for path in test_patch_files)
    quoted_test_patch_cleanup_files = " ".join(
        shlex.quote(path) for path in test_patch_cleanup_files
    )

    reset_test_patch_files = (
        f"git checkout {shlex.quote(base_commit)} -- {quoted_test_patch_files}"
        if quoted_test_patch_files
        else ":"
    )
    cleanup_lines: list[str] = []
    if quoted_test_patch_cleanup_files:
        cleanup_lines = [
            f"for path in {quoted_test_patch_cleanup_files}; do",
            f'    if ! git cat-file -e "{base_commit}:$path" 2>/dev/null; then',
            '        git rm -rf --cached --ignore-unmatch -- "$path" >/dev/null 2>&1 || true',
            '        rm -rf -- "$path"',
            "    fi",
            "done",
        ]
    else:
        cleanup_lines = [":"]
    cleanup_block = "\n".join(cleanup_lines)

    test_files = get_test_directives({"repo": repo, "test_patch": test_patch})
    quoted_test_files = " ".join(shlex.quote(path) for path in test_files)

    lines: list[str] = [
        'LOG_FILE="${LOG_FILE:-$(mktemp)}"',
        "export LOG_FILE",
        'TEST_PATCH_FILE="$(mktemp)"',
        "exec 3>&1 4>&2",
        'exec > >(tee -a "$LOG_FILE") 2>&1',
        "",
        f"cd {repo_directory}",
        "set +x",
        "source /opt/miniconda3/bin/activate",
        f"conda activate {conda_env}",
        "set -x",
        "",
    ]
    if repo_specific_setup_command:
        lines.extend(repo_specific_setup_command)
    if repo_specific_install_command:
        lines.append(repo_specific_install_command)

    lines.extend(
        [
            "",
            reset_test_patch_files,
            cleanup_block,
            "",
            f"printf '%s\\n' {shlex.quote(test_patch)} > \"$TEST_PATCH_FILE\"",
            'if git apply --check "$TEST_PATCH_FILE" && git apply "$TEST_PATCH_FILE"; then',
            "    set +x",
            f"    {test_command} {quoted_test_files} || true",
            "else",
            '    echo "SWE_CC_TEST_PATCH_APPLY_FAILED"',
            "fi",
            "exec 1>&3 2>&4",
            "",
            reset_test_patch_files,
            cleanup_block,
            'rm -f "$TEST_PATCH_FILE"',
        ]
    )
    return "\n".join(lines)


def format_oracle_commit_message(project: str, instance_id: str) -> str:
    """Format a repository-appropriate commit subject line for the oracle solution."""
    issue_match = re.search(r"-(\d+)$", instance_id)
    issue_num = issue_match.group(1) if issue_match else ""
    if project == "django":
        if issue_num:
            return f"Fixed #{issue_num} -- Applied verified fix."
        return "Applied verified fix."
    if issue_num:
        return f"Fix issue #{issue_num}"
    return "Fix reported issue"


def format_oracle_pr_description(
    project: str, instance_id: str, repo: str, patch: str
) -> str:
    """Build a structured pull-request description for the oracle solution."""
    issue_match = re.search(r"-(\d+)$", instance_id)
    issue_num = issue_match.group(1) if issue_match else ""
    changed_files = list(
        dict.fromkeys(
            path
            for path in re.findall(r"^\+\+\+ b/(.*)$", patch, re.MULTILINE)
            if path != "/dev/null"
        )
    )
    files_list = (
        "\n".join(f"- `{p}`" for p in changed_files)
        if changed_files
        else "- Modified repository source files"
    )
    issue_line = f"Fixes #{issue_num}." if issue_num else f"Addresses `{instance_id}`."
    parts = [
        f"#### References to other Issues or PRs\n\n{issue_line}",
        f"#### Brief description of what is fixed or changed\n\n"
        f"Applies the verified fix for `{instance_id}` in `{repo}`.\n\n"
        f"Changed files:\n{files_list}",
    ]
    if project == "sympy":
        parts.append(
            "#### Release Notes\n\n"
            "<!-- BEGIN RELEASE NOTES -->\n"
            "NO ENTRY\n"
            "<!-- END RELEASE NOTES -->"
        )
    return "\n\n".join(parts) + "\n"
