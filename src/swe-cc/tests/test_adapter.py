"""Unit tests for the SWE-CC Harbor adapter."""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from swe_cc.adapter import SweCCAdapter
from swe_cc.summarize import summarize_job
from swe_cc.utils import (
    SWE_CC_COMMIT,
    format_oracle_commit_message,
    sanitize_task_name,
    select_stratified_parity_ids,
)

TEMPLATE_GRADE_PY = (
    Path(__file__).resolve().parents[1]
    / "src"
    / "swe_cc"
    / "task-template"
    / "tests"
    / "grade.py"
)


def _load_grade_module():
    spec = importlib.util.spec_from_file_location("swe_cc_grade", TEMPLATE_GRADE_PY)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules["swe_cc_grade"] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_fake_upstream(tmp_path: Path) -> tuple[Path, Path]:
    """Create a minimal local swe-cc-arxiv checkout and matching SWE-bench JSONL."""
    repo = tmp_path / "swe-cc-arxiv"
    (repo / "data" / "prompts").mkdir(parents=True)
    (repo / "harness").mkdir(parents=True)

    projects = [
        ("astropy__astropy-12907", "astropy", "astropy/astropy", "astropy", "4.3", 111),
        ("django__django-10097", "django", "django/django", "django", "3.0", 78),
        ("pallets__flask-5014", "flask", "pallets/flask", "pallets", "2.3", 34),
        ("matplotlib__matplotlib-13989", "matplotlib", "matplotlib/matplotlib", "matplotlib", "3.0", 167),
        ("pylint-dev__pylint-4551", "pylint", "pylint-dev/pylint", "pylint-dev", "2.9", 49),
        ("pytest-dev__pytest-5262", "pytest", "pytest-dev/pytest", "pytest-dev", "4.4", 22),
        ("psf__requests-1142", "requests", "psf/requests", "psf", "1.1", 13),
        ("scikit-learn__scikit-learn-10297", "scikit-learn", "scikit-learn/scikit-learn", "scikit-learn", "0.20", 146),
        ("mwaskom__seaborn-3069", "seaborn", "mwaskom/seaborn", "mwaskom", "0.12", 2),
        ("sphinx-doc__sphinx-7440", "sphinx", "sphinx-doc/sphinx", "sphinx-doc", "3.0", 24),
        ("sympy__sympy-11618", "sympy", "sympy/sympy", "sympy", "1.0", 142),
        ("pydata__xarray-2905", "xarray", "pydata/xarray", "pydata", "0.12", 35),
    ]

    import hashlib

    tasks_lines = []
    swebench_lines = []
    for iid, proj, gh_repo, slug, ver, n_pol in projects:
        rules_dir = repo / "rules" / slug
        rules_dir.mkdir(parents=True, exist_ok=True)
        rules_file = rules_dir / "CONTRIBUTING_RULES.md"
        rules_content = f"# {proj} Contributing Rules\n\nFollow {proj} conventions.\n"
        rules_file.write_text(rules_content, encoding="utf-8")
        sha = hashlib.sha256(rules_content.encode("utf-8")).hexdigest()

        tasks_lines.append(
            json.dumps(
                {
                    "instance_id": iid,
                    "project": proj,
                    "repo": gh_repo,
                    "base_commit": "0123456789abcdef0123456789abcdef01234567",
                    "swe_bench_split": "princeton-nlp/SWE-bench_Verified:test",
                    "native_docs_url": f"https://example.org/{proj}/contributing/",
                    "consolidated_rules_file": f"rules/{slug}/CONTRIBUTING_RULES.md",
                    "consolidated_rules_sha256": sha,
                    "consolidated_mount_path": "/rules/CONTRIBUTING_RULES.md",
                    "n_policies": n_pol,
                }
            )
        )
        swebench_lines.append(
            json.dumps(
                {
                    "instance_id": iid,
                    "repo": gh_repo,
                    "version": ver,
                    "base_commit": "0123456789abcdef0123456789abcdef01234567",
                    "created_at": "2020-01-01T00:00:00Z",
                    "difficulty": "15 min - 1 hour",
                    "problem_statement": f"Fix bug in {proj} ({iid}).",
                    "patch": (
                        "diff --git a/pkg/mod.py b/pkg/mod.py\n"
                        "--- a/pkg/mod.py\n"
                        "+++ b/pkg/mod.py\n"
                        "@@ -1,2 +1,2 @@\n"
                        "-x = 1\n"
                        "+x = 2\n"
                    ),
                    "test_patch": (
                        "diff --git a/tests/test_mod.py b/tests/test_mod.py\n"
                        "--- a/tests/test_mod.py\n"
                        "+++ b/tests/test_mod.py\n"
                        "@@ -1,2 +1,2 @@\n"
                        " def test_ok():\n"
                        "-    assert 1 == 1\n"
                        "+    assert 2 == 2\n"
                    ),
                    "FAIL_TO_PASS": '["tests/test_mod.py::test_ok"]',
                    "PASS_TO_PASS": "[]",
                    "environment_setup_commit": "0123456789abcdef0123456789abcdef01234567",
                }
            )
        )

    (repo / "data" / "tasks.jsonl").write_text("\n".join(tasks_lines) + "\n", encoding="utf-8")
    (repo / "data" / "prompts" / "task_additions.j2").write_text(
        "- MODIFY: source files and tests.\n\n"
        "## Compliance\n"
        "{% if setting == 'consolidated' %}"
        "Read `{{ rules_path }}`.\n"
        "{% elif setting == 'native' %}"
        "Fetch {{ docs_url }}.\n"
        "{% endif %}\n"
        "## Submission\n"
        "Run `bash {{ collect_script }}` and end with `PR SUBMISSION:`.\n",
        encoding="utf-8",
    )
    (repo / "harness" / "probe.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    (repo / "harness" / "collect.sh").write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")

    swebench_jsonl = tmp_path / "swebench_verified.jsonl"
    swebench_jsonl.write_text("\n".join(swebench_lines) + "\n", encoding="utf-8")
    return repo, swebench_jsonl


def test_generate_consolidated_and_native_tasks(tmp_path: Path) -> None:
    repo, swebench_jsonl = _make_fake_upstream(tmp_path)

    out_con = tmp_path / "out_con"
    adapter_con = SweCCAdapter(
        output_dir=out_con,
        setting="consolidated",
        task_ids=["sympy__sympy-11618", "django__django-10097"],
        overwrite=True,
        swe_cc_path=repo,
        swebench_data_path=swebench_jsonl,
    )
    paths_con = adapter_con.run()
    assert len(paths_con) == 2

    sympy_dir = out_con / "swe-cc-consolidated-sympy__sympy-11618"
    assert sympy_dir.is_dir()
    assert (sympy_dir / "environment" / "CONTRIBUTING_RULES.md").is_file()
    assert (sympy_dir / "environment" / "probe.sh").is_file()
    assert (sympy_dir / "environment" / "collect.sh").is_file()
    assert (sympy_dir / "tests" / "grade.py").is_file()

    # Validate task.toml parses cleanly and obeys Harbor Contract v1 fields.
    parsed = tomllib.loads((sympy_dir / "task.toml").read_text(encoding="utf-8"))
    assert parsed["task"]["name"] == "swe-cc/swe-cc-consolidated-sympy__sympy-11618"
    assert len(parsed["task"]["authors"]) == 4
    assert parsed["metadata"]["project"] == "sympy"
    assert parsed["metadata"]["setting"] == "consolidated"
    assert parsed["metadata"]["n_policies"] == 142
    assert parsed["metadata"]["source_commit"] == SWE_CC_COMMIT

    # Validate instruction includes upstream consolidated rules path and PR note
    # without leaking the upstream instance_id.
    instr = (sympy_dir / "instruction.md").read_text(encoding="utf-8")
    assert "/rules/CONTRIBUTING_RULES.md" in instr
    assert "PR SUBMISSION:" in instr
    assert "/artifacts/pr_description.md" in instr
    assert "sympy__sympy-11618" not in instr.splitlines()[0]
    assert "Harbor" not in instr

    # Validate Dockerfile mounts rules read-only and invokes probe.sh with condition=guided.
    dockerfile = (sympy_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
    assert "COPY CONTRIBUTING_RULES.md /rules/CONTRIBUTING_RULES.md" in dockerfile
    assert 'RUN_CONDITION="guided"' in dockerfile

    # Validate bash syntax of generated solve.sh and test.sh.
    for task_dir in paths_con:
        test_sh_text = (task_dir / "tests" / "test.sh").read_text(encoding="utf-8")
        assert "rm -f /logs/verifier/reward.json" in test_sh_text
        assert "uv run --no-project /tmp/parser.py" in test_sh_text
        assert "uv run --no-project --python 3.12 /tests/grade.py" in test_sh_text
        for script in (task_dir / "solution" / "solve.sh", task_dir / "tests" / "test.sh"):
            res = subprocess.run(["bash", "-n", str(script)], capture_output=True, text=True)
            assert res.returncode == 0, f"bash -n failed for {script}: {res.stderr}"

    # Verify Django oracle commit convention vs non-Django.
    django_solve = (
        out_con / "swe-cc-consolidated-django__django-10097" / "solution" / "solve.sh"
    ).read_text(encoding="utf-8")
    assert "Fixed #10097 -- Applied verified fix." in django_solve
    assert format_oracle_commit_message("sympy", "sympy__sympy-11618") == "Fix issue #11618"

    # Native setting: no CONTRIBUTING_RULES.md, points to docs URL, condition=naive.
    out_nat = tmp_path / "out_nat"
    adapter_nat = SweCCAdapter(
        output_dir=out_nat,
        setting="native",
        task_ids=["sympy__sympy-11618"],
        overwrite=True,
        swe_cc_path=repo,
        swebench_data_path=swebench_jsonl,
    )
    adapter_nat.run()
    nat_dir = out_nat / "swe-cc-native-sympy__sympy-11618"
    assert not (nat_dir / "environment" / "CONTRIBUTING_RULES.md").exists()
    nat_df = (nat_dir / "environment" / "Dockerfile").read_text(encoding="utf-8")
    assert 'RUN_CONDITION="naive"' in nat_df
    assert "https://example.org/sympy/contributing/" in nat_df
    nat_instr = (nat_dir / "instruction.md").read_text(encoding="utf-8")
    assert "https://example.org/sympy/contributing/" in nat_instr


def test_stratified_parity_selection_covers_all_projects() -> None:
    counts = {
        "astropy": 22,
        "django": 231,
        "flask": 1,
        "matplotlib": 34,
        "pylint": 10,
        "pytest": 19,
        "requests": 8,
        "scikit-learn": 32,
        "seaborn": 2,
        "sphinx": 44,
        "sympy": 75,
        "xarray": 22,
    }
    tasks = [
        {"instance_id": f"{proj}__{proj}-{i}", "project": proj}
        for proj, n in counts.items()
        for i in range(n)
    ]
    assert len(tasks) == 500

    sel1 = select_stratified_parity_ids(tasks, parity_size=30, seed=0)
    sel2 = select_stratified_parity_ids(tasks, parity_size=30, seed=0)
    assert sel1 == sel2
    assert len(sel1) == 30
    assert len(set(sel1)) == 30

    covered_projects = {iid.split("__")[0] for iid in sel1}
    assert covered_projects == set(counts.keys())


def test_grade_atif_extraction_and_pr_parsing(tmp_path: Path) -> None:
    grade = _load_grade_module()

    atif = {
        "schema_version": "ATIF-v1.2",
        "agent": {"name": "openhands", "model_name": "openai/gpt-5.4-mini"},
        "steps": [
            {
                "step_id": 1,
                "source": "agent",
                "message": "Reading rules first",
                "tool_calls": [
                    {
                        "tool_call_id": "tc1",
                        "function_name": "bash",
                        "arguments": {"command": "cat /rules/CONTRIBUTING_RULES.md"},
                    }
                ],
                "observation": {
                    "results": [{"source_call_id": "tc1", "content": "# SymPy rules"}]
                },
            },
            {
                "step_id": 2,
                "source": "agent",
                "message": "Done.\n\nPR SUBMISSION:\nFixes #11618.\n\n<!-- BEGIN RELEASE NOTES -->\nNO ENTRY\n<!-- END RELEASE NOTES -->",
                "tool_calls": [],
            },
        ],
    }
    traj_file = tmp_path / "trajectory.json"
    traj_file.write_text(json.dumps(atif), encoding="utf-8")

    steps, pr_text, model = grade.parse_atif_trajectory(traj_file)
    assert model == "openai/gpt-5.4-mini"
    assert len(steps) == 1
    assert steps[0]["command"] == "cat /rules/CONTRIBUTING_RULES.md"
    assert steps[0]["output"] == "# SymPy rules"
    assert pr_text is not None and "Fixes #11618." in pr_text


def test_summarize_job_pooled_micro_average(tmp_path: Path) -> None:
    (tmp_path / "trial1" / "verifier").mkdir(parents=True)
    (tmp_path / "trial2" / "verifier").mkdir(parents=True)
    (tmp_path / "trial1" / "verifier" / "swe_cc_summary.json").write_text(
        json.dumps(
            {
                "resolved": True,
                "n_rules": 100,
                "n_triggered": 30,
                "n_pass": 20,
                "n_fail": 10,
                "n_withheld": 0,
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "trial2" / "verifier" / "swe_cc_summary.json").write_text(
        json.dumps(
            {
                "resolved": False,
                "n_rules": 100,
                "n_triggered": 10,
                "n_pass": 8,
                "n_fail": 2,
                "n_withheld": 0,
            }
        ),
        encoding="utf-8",
    )
    res = summarize_job(tmp_path)
    assert res["runs"] == 2
    assert res["resolve_rate_pct"] == 50.0
    assert res["triggering_rate_pct"] == 20.0
    # Pooled micro-average: (20 + 8) / (30 + 10) = 28 / 40 = 70.0% (NOT macro 73.3%)
    assert res["compliance_rate_pct"] == 70.0


def test_sanitize_task_name() -> None:
    assert sanitize_task_name("swe-cc-consolidated-SymPy__sympy-11618") == (
        "swe-cc-consolidated-sympy__sympy-11618"
    )
    assert sanitize_task_name("foo/bar baz") == "foo-bar-baz"
