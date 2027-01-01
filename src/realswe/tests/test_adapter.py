"""Strictly offline unit tests for the RealSWE Harbor adapter.

Covers: bundled 381/381 digest pins, splits (full/verified/pro/parity),
task.toml schema (`version = "1.0"` + Harbor TaskConfig), Verified repo
commands/directives across all 10 repos, Pro fallback commands across
Go/Python/JS/TS, official Pro script copy + Jest patch, leak gate,
no-canary source check, and optional local-checkout 381-task checks.
No Docker, no network clones, no paid APIs.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tomllib
from pathlib import Path

import pytest

from realswe.adapter import (
    CANARY,
    UPSTREAM_AUTHORS,
    env_dockerfile,
    instruction_md,
    pinned_ref_for,
    scan_leaks,
    select_tasks,
    slug_for,
    task_toml,
    write_task,
)
from realswe.parents import find_digest_pins, parse_test_list
from realswe.pro_fallback import (
    build_pro_fallback_parser_py,
    build_pro_fallback_run_script,
    build_pro_test_sh,
)
from realswe.upstream import PINNED_COMMIT, PRO_SCRIPTS_COMMIT, _head_is_pinned, load_inventory
from realswe.verified_specs import (
    VERIFIED_REPO_SPECS,
    build_verified_test_sh,
    extract_patch_paths,
    get_test_directives,
    repo_spec_for,
)

PKG_DIR = Path(__file__).resolve().parents[1]
TEMPLATE_DIR = PKG_DIR / "src" / "realswe" / "task-template"


def _synthetic_rows() -> list[dict]:
    """Build deterministic multi-stratum rows for strictly offline tests."""
    rows: list[dict] = []
    idx = 0
    for source, repos in (
        ("swebench_verified", ["astropy/astropy", "django/django", "sympy/sympy"]),
        ("swebench_pro", ["flipt-io/flipt", "ansible/ansible", "element-hq/element-web"]),
    ):
        for issue_type in ("bug", "feature"):
            for comp in ("P", "PA"):
                for r in repos:
                    idx += 1
                    rows.append({
                        "instance_id": f"{r.replace('/', '__')}-{idx:04d}",
                        "repo": r,
                        "base_commit": "a" * 40,
                        "issue_type": issue_type,
                        "problem_statement": f"Fix issue {idx} in {r}.",
                        "composition": comp,
                        "source": source,
                        "image_name": f"example/{source}-{idx}:latest",
                    })
    return rows


# --------------------------------------------------------------------------- #
# pins, templates, & metadata
# --------------------------------------------------------------------------- #

def test_pinned_commits_are_full_shas() -> None:
    for sha in (PINNED_COMMIT, PRO_SCRIPTS_COMMIT):
        assert len(sha) == 40
        int(sha, 16)


def test_bundled_digest_pins_cover_all_381_with_valid_sha256() -> None:
    pins = find_digest_pins()
    assert len(pins) == 381
    for iid, entry in pins.items():
        assert entry["instance_id"] == iid
        assert entry["http_status"] == 200
        digest = entry["digest"]
        assert digest.startswith("sha256:") and len(digest) == 71, iid
        assert entry["pinned_ref"] == f"{entry['repo']}@{digest}"


def test_template_files_and_contract() -> None:
    for rel in (
        "task.toml",
        "instruction.md",
        "environment/Dockerfile",
        "solution/solve.sh",
        "tests/test.sh",
        "tests/verify.py",
    ):
        assert (TEMPLATE_DIR / rel).is_file(), rel

    tpl = tomllib.loads((TEMPLATE_DIR / "task.toml").read_text(encoding="utf-8"))
    assert tpl["version"] == "1.0"
    assert tpl["task"]["name"] == "gyuhyeong-k/realswe__{instance_id}"
    assert [a["name"] for a in tpl["task"]["authors"]] == list(UPSTREAM_AUTHORS)
    assert tpl["environment"]["network_mode"] == "no-network"
    assert "environment_mode" not in tpl["verifier"]

    test_sh = (TEMPLATE_DIR / "tests" / "test.sh").read_text(encoding="utf-8")
    assert "/logs/verifier/reward" in test_sh
    assert "set -euo pipefail" in test_sh


def test_canary_marker_not_leaked_into_source_files() -> None:
    needle = "canary " + "GUID"
    for p in PKG_DIR.rglob("*"):
        if ".venv" in p.parts or "__pycache__" in p.parts or not p.is_file():
            continue
        if p.suffix in {".py", ".toml", ".md", ".yaml", ".yml", ".json", ".txt", ".sh"}:
            assert needle not in p.read_text(encoding="utf-8", errors="ignore"), p
    assert CANARY.startswith("harbor-canary")


def test_license_manifest_and_metadata_json() -> None:
    lic = json.loads((PKG_DIR / "LICENSE_MANIFEST.json").read_text(encoding="utf-8"))
    assert lic["realswe_own_license"]["spdx"] == "MIT"
    assert len(lic["repos"]) == 21

    meta = json.loads((PKG_DIR / "adapter_metadata.json").read_text(encoding="utf-8"))
    assert meta[0]["adapter_name"] == "realswe"
    assert meta[0]["original_benchmark"][0]["size"] == 381
    assert meta[0]["harbor_adapter"][0]["parity_costs"] is None

    parity = json.loads((PKG_DIR / "parity_experiment.json").read_text(encoding="utf-8"))
    assert parity[0]["adapter_name"] == "realswe"
    assert parity[0]["number_of_runs"] == 0
    assert parity[0]["metrics"][0]["original"] is None


# --------------------------------------------------------------------------- #
# splits & rendering
# --------------------------------------------------------------------------- #

def test_select_tasks_splits_and_errors() -> None:
    rows = _synthetic_rows()
    assert len(select_tasks(rows, split="full")) == len(rows)
    assert all(t["source"] == "swebench_verified" for t in select_tasks(rows, split="verified"))
    assert all(t["source"] == "swebench_pro" for t in select_tasks(rows, split="pro"))
    assert len(select_tasks(rows, split="full", limit=4)) == 4

    picked = select_tasks(rows, split="parity")
    # Every (source, issue_type, composition) cell represented
    assert len({(t["source"], t["issue_type"], t["composition"]) for t in picked}) == 8

    with pytest.raises(ValueError, match="unknown task ids"):
        select_tasks(rows, task_ids=["nonexistent__task-999"])
    with pytest.raises(ValueError, match="unknown split"):
        select_tasks(rows, split="bogus")


def test_task_toml_and_dockerfiles_for_verified_and_pro() -> None:
    rows = _synthetic_rows()
    v_row = next(r for r in rows if r["source"] == "swebench_verified")
    p_row = next(r for r in rows if r["source"] == "swebench_pro")

    v_toml = tomllib.loads(task_toml(v_row, "repo/v@sha256:" + "0" * 64))
    assert v_toml["version"] == "1.0"
    assert v_toml["task"]["name"] == slug_for(v_row["instance_id"])
    assert len(v_toml["task"]["authors"]) == 5
    assert v_toml["environment"]["network_mode"] == "no-network"
    assert "docker_image" not in v_toml["environment"]  # wrapper Dockerfile must run

    v_df = env_dockerfile(v_row, "repo/v@sha256:" + "0" * 64)
    assert "FROM repo/v@sha256:" in v_df
    assert "WORKDIR /testbed" in v_df

    p_df = env_dockerfile(p_row, "repo/p@sha256:" + "1" * 64)
    assert "FROM repo/p@sha256:" in p_df
    assert "ENTRYPOINT []" in p_df
    assert "WORKDIR /app" in p_df
    assert f"git reset --hard {p_row['base_commit']}" in p_df
    assert "before_repo_set_cmd" not in p_df

    assert "`/testbed`" in instruction_md(v_row)
    assert "`/app`" in instruction_md(p_row)


def test_task_toml_parses_with_harbor_models() -> None:
    """Generated task.toml must validate under Harbor's TaskConfig."""
    harbor_python = (
        Path.home() / "AppData" / "Roaming" / "uv" / "tools" / "harbor" / "Scripts" / "python.exe"
    )
    if not harbor_python.is_file():
        harbor_bin = shutil.which("harbor")
        if harbor_bin is None:
            pytest.skip("harbor CLI not installed")
        candidates = list(Path(harbor_bin).resolve().parents[0].glob("**/python*"))
        if not candidates:
            pytest.skip("harbor venv python not found")
        harbor_python = candidates[0]
    row = _synthetic_rows()[0]
    toml_text = task_toml(row)
    code = (
        "from harbor.models.task.config import TaskConfig\n"
        f"cfg = TaskConfig.model_validate_toml({toml_text!r})\n"
        "print(cfg.environment.network_mode)\n"
    )
    proc = subprocess.run(
        [str(harbor_python), "-c", code],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr[-1500:]
    assert "NO_NETWORK" in proc.stdout


# --------------------------------------------------------------------------- #
# Verified specs & Pro fallback helpers
# --------------------------------------------------------------------------- #

def test_verified_specs_cover_all_10_repos_and_directives() -> None:
    expected_repos = {
        "astropy/astropy",
        "django/django",
        "matplotlib/matplotlib",
        "mwaskom/seaborn",
        "pydata/xarray",
        "pylint-dev/pylint",
        "pytest-dev/pytest",
        "scikit-learn/scikit-learn",
        "sphinx-doc/sphinx",
        "sympy/sympy",
    }
    assert set(VERIFIED_REPO_SPECS) == expected_repos
    for r in expected_repos:
        assert repo_spec_for(r)["log_parser"] in ("pytest", "django", "sympy")

    dj_patch = (
        "diff --git a/tests/queries/test_q.py b/tests/queries/test_q.py\n"
        "--- a/tests/queries/test_q.py\n"
        "+++ b/tests/queries/test_q.py\n"
        "@@ -1 +1 @@\n-a\n+b\n"
    )
    assert get_test_directives("django/django", dj_patch) == ["queries.test_q"]
    assert get_test_directives("astropy/astropy", dj_patch) == ["tests/queries/test_q.py"]

    tracked, all_p = extract_patch_paths(
        "--- /dev/null\n+++ b/tests/test_new.py\n--- a/tests/test_old.py\n+++ b/tests/test_old.py\n"
    )
    assert tracked == ["tests/test_old.py"]
    assert all_p == ["tests/test_old.py", "tests/test_new.py"]

    sh = build_verified_test_sh({
        "repo": "django/django",
        "base_commit": "deadbeef" * 5,
        "test_patch": dj_patch,
    })
    assert "set -euo pipefail" in sh
    assert "printf '0\\n'" not in sh  # must NOT pre-seed 0
    assert "./tests/runtests.py" in sh
    assert "queries.test_q" in sh
    assert "python3 /tests/verify.py" in sh


def test_pro_fallback_commands_and_parser() -> None:
    go_sh = build_pro_fallback_run_script({
        "repo_language": "go",
        "fail_to_pass": ["TestFoo", "TestBar"],
        "pass_to_pass": [],
        "selected_test_files_to_run": [],
    })
    assert "go test -run" in go_sh and "TestFoo" in go_sh

    js_mono = build_pro_fallback_run_script({
        "repo_language": "js",
        "fail_to_pass": ["x"],
        "selected_test_files_to_run": ["applications/mail/src/a.test.ts"],
    })
    assert "cd /app/applications/mail" in js_mono and "npm test -- src/a.test.ts" in js_mono

    js_pipe = build_pro_fallback_run_script({
        "repo_language": "js",
        "fail_to_pass": ["test/a.spec.js | handles foo"],
        "selected_test_files_to_run": [],
    })
    assert "--maxWorkers=1 --forceExit" in js_pipe and "test/a.spec.js" in js_pipe

    py_sh = build_pro_fallback_run_script({
        "repo_language": "python",
        "fail_to_pass": ["tests/test_x.py::test_ok"],
        "selected_test_files_to_run": ["tests/test_x.py"],
    })
    assert "python3 -m pytest" in py_sh

    pro_test_sh = build_pro_test_sh()
    assert "set -euo pipefail" in pro_test_sh
    assert "python3 /tests/parser.py" in pro_test_sh
    assert "python3 /tests/verify.py" in pro_test_sh

    # Verify fallback parser syntax compiles cleanly
    compile(build_pro_fallback_parser_py(), "parser.py", "exec")


def test_parse_test_list_encodings() -> None:
    assert parse_test_list('["a", "b"]') == ["a", "b"]
    assert parse_test_list("['a', 'b']") == ["a", "b"]
    assert parse_test_list("[]") == []
    assert parse_test_list(None) == []


# --------------------------------------------------------------------------- #
# end-to-end offline write_task + leak gate
# --------------------------------------------------------------------------- #

def test_write_task_verified_and_pro_end_to_end(tmp_path: Path) -> None:
    v_row = {
        "instance_id": "astropy__astropy-13579",
        "repo": "astropy/astropy",
        "base_commit": "a" * 40,
        "issue_type": "bug",
        "problem_statement": "World to pixel slicing returns wrong values.",
        "composition": "P",
        "source": "swebench_verified",
        "image_name": "swebench/sweb.eval.x86_64.astropy_1776_astropy-13579:latest",
    }
    v_spec = {
        "source": "swebench_verified",
        "instance_id": v_row["instance_id"],
        "repo": v_row["repo"],
        "base_commit": v_row["base_commit"],
        "patch": "diff --git a/astropy/wcs/wcsapi/wrappers/sliced_wcs.py b/astropy/wcs/wcsapi/wrappers/sliced_wcs.py\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n",
        "test_patch": "diff --git a/astropy/wcs/wcsapi/wrappers/tests/test_sliced_wcs.py b/astropy/wcs/wcsapi/wrappers/tests/test_sliced_wcs.py\n--- a/astropy/wcs/wcsapi/wrappers/tests/test_sliced_wcs.py\n+++ b/astropy/wcs/wcsapi/wrappers/tests/test_sliced_wcs.py\n@@ -1 +1 @@\n-1\n+2\n",
        "fail_to_pass": ["astropy/wcs/wcsapi/wrappers/tests/test_sliced_wcs.py::test_coupled_world_slicing"],
        "pass_to_pass": [],
        "version": "5.0",
    }
    pins = find_digest_pins()
    pinned = pinned_ref_for(v_row, pins)
    assert "@sha256:" in pinned

    out_v = write_task(v_row, tmp_path / "out", overwrite=True, spec=v_spec, pinned_ref=pinned)
    for rel in (
        "task.toml",
        "instruction.md",
        "environment/Dockerfile",
        "solution/solve.sh",
        "solution/gold.patch",
        "tests/test.sh",
        "tests/verify.py",
        "tests/spec.json",
        "tests/test_patch.diff",
    ):
        assert (out_v / rel).is_file(), rel
    assert json.loads((out_v / "tests" / "spec.json").read_text())["log_parser"] == "pytest"

    # Pro task with official run_scripts dir -> copies and patches Jest flags
    p_row = {
        "instance_id": "instance_element-hq__element-web-demo",
        "repo": "element-hq/element-web",
        "base_commit": "b" * 40,
        "issue_type": "feature",
        "problem_statement": "Add widget toggle option.",
        "composition": "PA",
        "source": "swebench_pro",
        "image_name": "jefzda/sweap-images:element.demo",
    }
    p_spec = {
        "source": "swebench_pro",
        "instance_id": p_row["instance_id"],
        "repo": p_row["repo"],
        "base_commit": p_row["base_commit"],
        "patch": "diff --git a/src/Widget.tsx b/src/Widget.tsx\n--- a/x\n+++ b/x\n@@ -1 +1 @@\n-a\n+b\n",
        "test_patch": "diff --git a/test/Widget-test.tsx b/test/Widget-test.tsx\n--- a/t\n+++ b/t\n@@ -1 +1 @@\n-1\n+2\n",
        "fail_to_pass": ["test/Widget-test.tsx | toggles widget"],
        "pass_to_pass": [],
        "before_repo_set_cmd": "git reset --hard bbb\ngit checkout ccc -- test/Widget-test.tsx",
        "selected_test_files_to_run": ["test/Widget-test.tsx"],
        "repo_language": "js",
    }
    scripts_dir = tmp_path / "pro_scripts" / p_row["instance_id"]
    scripts_dir.mkdir(parents=True)
    (scripts_dir / "run_script.sh").write_text(
        "#!/bin/bash\nnpx jest --verbose --silent \"$1\"\n", encoding="utf-8"
    )
    (scripts_dir / "parser.py").write_text("#!/usr/bin/env python3\n", encoding="utf-8")

    out_p = write_task(
        p_row,
        tmp_path / "out",
        overwrite=True,
        spec=p_spec,
        pinned_ref="jefzda/sweap-images@sha256:" + "2" * 64,
        pro_scripts_dir=tmp_path / "pro_scripts",
    )
    assert "--maxWorkers=1 --forceExit" in (out_p / "tests" / "run_script.sh").read_text()
    assert json.loads((out_p / "tests" / "spec.json").read_text())["pro_scripts_mode"] == "official"

    # Leak gate: planting hidden gold header inside problem_statement fails loudly
    leaky_row = {**v_row, "problem_statement": v_spec["patch"].splitlines()[0]}
    with pytest.raises(RuntimeError, match="hidden-input leak"):
        write_task(leaky_row, tmp_path / "leaky", overwrite=True, spec=v_spec, pinned_ref=pinned)


def test_scan_leaks_helper(tmp_path: Path) -> None:
    (tmp_path / "a.txt").write_text("clean\n", encoding="utf-8")
    (tmp_path / "b.txt").write_text("xx SECRET_NEEDLE yy\n", encoding="utf-8")
    assert scan_leaks(tmp_path, ["SECRET_NEEDLE"]) == ["b.txt"]
    assert scan_leaks(tmp_path, []) == []


def test_optional_local_upstream_inventory_matches_381_pins() -> None:
    """When a local pinned RealSWE checkout exists, verify 381/381 alignment (no network clone)."""
    candidates = [
        Path(os.environ["REALSWE_SOURCE_DIR"]) if os.environ.get("REALSWE_SOURCE_DIR") else None,
        PKG_DIR.parents[2] / "upstream" / "RealSWE",
        Path.home() / ".cache" / "harbor-realswe" / f"RealSWE-{PINNED_COMMIT[:12]}",
    ]
    up = next((c for c in candidates if c is not None and c.is_dir() and _head_is_pinned(c)), None)
    if up is None:
        pytest.skip("no local pinned RealSWE checkout present (strictly offline test)")
    rows = load_inventory(up)
    assert len(rows) == 381
    pins = find_digest_pins()
    assert {r["instance_id"] for r in rows} == set(pins)
    # Parity split picks 19 tasks covering all 8 strata
    picked = select_tasks(rows, split="parity")
    assert len(picked) == 19
    assert len({(r["source"], r["issue_type"], r["composition"]) for r in picked}) == 8
