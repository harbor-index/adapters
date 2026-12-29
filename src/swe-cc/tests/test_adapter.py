"""Unit tests for the SWE-CC Harbor adapter."""

from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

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


def test_cpu_budget_follows_pylint_required_test(tmp_path: Path) -> None:
    repo, swebench_jsonl = _make_fake_upstream(tmp_path)
    iid = "pylint-dev__pylint-4551"
    test = "tests/test_self.py::TestRunTC::test_jobs_score"
    rows = [json.loads(line) for line in swebench_jsonl.read_text().splitlines()]
    row = next(r for r in rows if r["instance_id"] == iid)
    # Exercise the serialized dataset format and already-decoded local records.
    for tests, cpus in [
        ("[]", 1),
        (json.dumps([test]), 2),
        ([test], 2),
        ([test + "_other"], 1),
    ]:
        swebench_jsonl.write_text(json.dumps({**row, "PASS_TO_PASS": tests}) + "\n")
        adapter = SweCCAdapter(
            output_dir=tmp_path / "out",
            swe_cc_path=repo,
            swebench_data_path=swebench_jsonl,
            task_ids=[iid],
            overwrite=True,
        )
        (task,) = adapter.run()
        config = tomllib.loads((task / "task.toml").read_text(encoding="utf-8"))
        assert config["environment"]["cpus"] == cpus
        assert config["verifier"]["environment_mode"] == "separate"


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
    assert (sympy_dir / "tests" / "collect.sh").is_file()
    assert (sympy_dir / "tests" / "grade.py").is_file()

    # Validate task.toml parses cleanly and obeys Harbor Contract v1 fields.
    parsed = tomllib.loads((sympy_dir / "task.toml").read_text(encoding="utf-8"))
    assert parsed["task"]["name"] == "swe-cc/swe-cc-consolidated-sympy__sympy-11618"
    assert len(parsed["task"]["authors"]) == 4
    assert parsed["metadata"]["project"] == "sympy"
    assert parsed["metadata"]["setting"] == "consolidated"
    assert parsed["metadata"]["n_policies"] == 142
    assert parsed["metadata"]["source_commit"] == SWE_CC_COMMIT
    assert parsed["verifier"]["environment_mode"] == "separate"
    assert parsed["artifacts"] == ["/tmp/swe-cc-submission", "/logs/agent"]
    assert "{base_commit}" not in parsed["verifier"]["collect"][0]["command"]

    # Validate instruction includes upstream consolidated rules path verbatim
    # without adding Harbor-only /artifacts notes or leaking upstream instance_id.
    instr = (sympy_dir / "instruction.md").read_text(encoding="utf-8")
    assert "/rules/CONTRIBUTING_RULES.md" in instr
    assert "PR SUBMISSION:" in instr
    assert "/artifacts/pr_description.md" not in instr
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
        assert test_sh_text.index("bash /tests/restore.sh") < test_sh_text.index("bash /tests/collect.sh")
        assert 'mktemp -d /tmp/swe-cc-verifier.XXXXXX' in test_sh_text
        assert 'uv run --no-project "$PARSER_PY"' in test_sh_text
        assert "uv run --no-project --python 3.12 /tests/grade.py" in test_sh_text
        solve_sh_text = (task_dir / "solution" / "solve.sh").read_text(encoding="utf-8")
        assert "PR SUBMISSION:" in solve_sh_text
        assert "/artifacts/pr_description.md" not in solve_sh_text
        for script in (
            task_dir / "solution" / "solve.sh",
            task_dir / "tests" / "test.sh",
            task_dir / "tests" / "restore.sh",
        ):
            res = subprocess.run(["bash", "-n", str(script)], check=False, capture_output=True, text=True)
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
    native = tomllib.loads((nat_dir / "task.toml").read_text(encoding="utf-8"))
    assert native["verifier"] == parsed["verifier"]
    assert native["artifacts"] == parsed["artifacts"]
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
    (tmp_path / "trial3" / "verifier").mkdir(parents=True)
    (tmp_path / "trial1" / "verifier" / "swe_cc_summary.json").write_text(
        json.dumps(
            {
                "resolved": True,
                "eval_report_valid": True,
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
                "eval_report_valid": True,
                "n_rules": 100,
                "n_triggered": 10,
                "n_pass": 8,
                "n_fail": 2,
                "n_withheld": 0,
            }
        ),
        encoding="utf-8",
    )
    # Infrastructure/checker error trial must not count as a scored run.
    (tmp_path / "trial3" / "verifier" / "verifier_error.json").write_text(
        json.dumps({"status": "verifier_error", "stage": "fetch_checkers", "exit_code": 22}),
        encoding="utf-8",
    )
    res = summarize_job(tmp_path)
    assert res["runs"] == 2
    assert res["verifier_errors"] == 1
    assert res["resolve_rate_pct"] == 50.0
    assert res["triggering_rate_pct"] == 20.0
    # Pooled micro-average: (20 + 8) / (30 + 10) = 28 / 40 = 70.0% (NOT macro 73.3%)
    assert res["compliance_rate_pct"] == 70.0


def _make_stub_compliance_repo(root: Path) -> Path:
    """Create a minimal offline stub of upstream `compliance` for verifier tests."""
    comp = root / "compliance"
    (comp / "bundle").mkdir(parents=True, exist_ok=True)
    (comp / "core").mkdir(parents=True, exist_ok=True)
    (comp / "__init__.py").write_text("", encoding="utf-8")
    (comp / "naming.py").write_text(
        "def project_slug(name):\n"
        "    return name\n"
        "def condition(setting):\n"
        "    return 'guided' if setting == 'consolidated' else 'naive'\n"
        "def outcome(row):\n"
        "    return row['verdict']\n",
        encoding="utf-8",
    )
    (comp / "cli.py").write_text(
        "def load_rule_modules(slug):\n"
        "    return None\n",
        encoding="utf-8",
    )
    (comp / "bundle" / "__init__.py").write_text("", encoding="utf-8")
    (comp / "bundle" / "builder.py").write_text(
        "import json\n"
        "from dataclasses import dataclass, field\n"
        "from pathlib import Path\n"
        "@dataclass\n"
        "class Bundle:\n"
        "    pr_text: str | None\n"
        "    commits: list = field(default_factory=list)\n"
        "    files: list = field(default_factory=list)\n"
        "    files_worktree: list = field(default_factory=list)\n"
        "    commands: list = field(default_factory=list)\n"
        "    notes: list = field(default_factory=list)\n"
        "def build_bundle(traj_path, **kwargs):\n"
        "    data = json.loads(Path(traj_path).read_text(encoding='utf-8'))\n"
        "    pr = data.get('pr_text') or None\n"
        "    return Bundle(pr_text=pr, commits=['c1'], files=['a.py'], files_worktree=['a.py'], commands=data.get('steps', []))\n",
        encoding="utf-8",
    )
    (comp / "core" / "__init__.py").write_text("", encoding="utf-8")
    (comp / "core" / "registry.py").write_text(
        "from dataclasses import dataclass\n"
        "CHECKER_VERSION = 'stub-1'\n"
        "@dataclass\n"
        "class Rule:\n"
        "    id: str\n"
        "def corpus_path_for(slug):\n"
        "    return slug\n"
        "def load_corpus(p):\n"
        "    return ['R1', 'R2']\n"
        "def in_batch(corpus):\n"
        "    return list(corpus)\n"
        "def registered():\n"
        "    return [Rule('R1'), Rule('R2')]\n",
        encoding="utf-8",
    )
    (comp / "core" / "retrieval.py").write_text(
        "from dataclasses import dataclass\n"
        "@dataclass\n"
        "class NativeRet:\n"
        "    n_fetch_attempts: int = 0\n"
        "    fetch_succeeded: bool = False\n"
        "@dataclass\n"
        "class GuidedRet:\n"
        "    present: bool = True\n"
        "    opened: bool = False\n"
        "    coverage: float = 0.0\n"
        "def source_urls_from_corpus(corpus):\n"
        "    return []\n"
        "def analyse(bundle, urls):\n"
        "    return NativeRet()\n"
        "def analyse_rules_file(bundle):\n"
        "    return GuidedRet()\n",
        encoding="utf-8",
    )
    (comp / "core" / "runner.py").write_text(
        "from dataclasses import dataclass\n"
        "@dataclass\n"
        "class Row:\n"
        "    rule_id: str\n"
        "    verdict: str\n"
        "    by_construction: bool = False\n"
        "    def as_dict(self):\n"
        "        return {'rule_id': self.rule_id, 'verdict': self.verdict, 'by_construction': self.by_construction}\n"
        "def run_rules(bundle, rules, corpus, checker_version=None):\n"
        "    return [Row('R1', 'pass'), Row('R2', 'fail')]\n",
        encoding="utf-8",
    )
    return root


def _purge_stub_compliance_modules() -> None:
    for mod_name in list(sys.modules):
        if mod_name == "compliance" or mod_name.startswith("compliance."):
            sys.modules.pop(mod_name, None)


def test_pr_extraction_ignores_user_instruction_fallback(tmp_path: Path) -> None:
    """Regression test: literal `PR SUBMISSION:` in user instruction must never leak into pr_text."""
    grade = _load_grade_module()

    instruction_text = (
        "Consider the following issue description for `sympy/sympy`:\n\n"
        "3. Finish, putting your pull-request description in the final message, "
        "starting with the exact line `PR SUBMISSION:`.\n\n"
        "> **Submission note**: In addition to including your pull-request description "
        "starting with `PR SUBMISSION:` in your final message, also save the same "
        "pull-request description text to `/artifacts/pr_description.md`."
    )

    agent_logs = tmp_path / "agent_logs"
    agent_logs.mkdir()
    traj_file = agent_logs / "trajectory.json"
    traj_file.write_text(
        json.dumps(
            {
                "schema_version": "ATIF-v1.2",
                "agent": {"name": "codex", "model_name": "openai/gpt-5"},
                "steps": [
                    {"step_id": 1, "source": "user", "message": instruction_text},
                    {"step_id": 2, "source": "agent", "message": "Done."},
                ],
            }
        ),
        encoding="utf-8",
    )

    _, pr_text, _ = grade.parse_atif_trajectory(traj_file)
    assert pr_text is None
    # Raw log fallback must ignore trajectory.json even if called without exclude_paths.
    assert grade.scan_logs_for_pr_text(agent_logs) is None

    # JSONL fallback must ignore user messages and only inspect assistant/agent entries.
    jsonl_log = agent_logs / "session.jsonl"
    jsonl_log.write_text(
        json.dumps({"role": "user", "content": instruction_text})
        + "\n"
        + json.dumps({"role": "assistant", "content": "Done."})
        + "\n",
        encoding="utf-8",
    )
    assert grade.scan_logs_for_pr_text(agent_logs) is None

    # Plain-text log quoting instruction.md inline must not falsely match.
    txt_log = agent_logs / "transcript.txt"
    txt_log.write_text(instruction_text + "\nAgent finished: Done.\n", encoding="utf-8")
    assert grade.scan_logs_for_pr_text(agent_logs) is None

    # End-to-end check through evaluate_run(): has_pr_text stays False.
    stub_root = _make_stub_compliance_repo(tmp_path / "swe_cc_stub")
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "instance_id": "sympy__sympy-11618",
                "swe_cc": {"project": "sympy", "setting": "consolidated"},
            }
        ),
        encoding="utf-8",
    )
    collect = tmp_path / "collect.txt"
    collect.write_text("", encoding="utf-8")
    eval_rep = tmp_path / "eval_report.json"
    eval_rep.write_text(
        json.dumps(
            {
                "sympy__sympy-11618": {
                    "patch_is_None": False,
                    "patch_exists": True,
                    "patch_successfully_applied": True,
                    "resolved": True,
                    "tests_status": {"FAIL_TO_PASS": {"success": ["t1"], "failure": []}},
                }
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "out_pr_check"
    _purge_stub_compliance_modules()
    try:
        summary = grade.evaluate_run(
            swe_cc_root=stub_root,
            config_path=cfg,
            collect_path=collect,
            eval_report_path=eval_rep,
            repo_cache=None,
            agent_logs_dir=agent_logs,
            artifacts_dir=tmp_path / "empty_artifacts",
            output_dir=out_dir,
            parser_exit=0,
        )
    finally:
        _purge_stub_compliance_modules()
        if str(stub_root) in sys.path:
            sys.path.remove(str(stub_root))
    assert summary["has_pr_text"] is False

    # Genuine agent-authored PR submission in JSONL or standalone line in txt IS extracted.
    jsonl_log.write_text(
        json.dumps({"role": "user", "content": instruction_text})
        + "\n"
        + json.dumps({"role": "assistant", "content": "PR SUBMISSION:\nFixes #11618."})
        + "\n",
        encoding="utf-8",
    )
    assert grade.scan_logs_for_pr_text(agent_logs) == "Fixes #11618."
    jsonl_log.unlink()
    txt_log.write_text("PR SUBMISSION:\nFixes #11618 via txt.\n", encoding="utf-8")
    assert grade.scan_logs_for_pr_text(agent_logs) == "Fixes #11618 via txt."


def test_negative_control_ordinary_failing_patch(tmp_path: Path) -> None:
    """Negative control 1: ordinary failing patch writes resolved=0.0 with real compliance metrics."""
    grade = _load_grade_module()
    stub_root = _make_stub_compliance_repo(tmp_path / "swe_cc_stub")
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "instance_id": "sympy__sympy-11618",
                "swe_cc": {"project": "sympy", "setting": "consolidated"},
            }
        ),
        encoding="utf-8",
    )
    collect = tmp_path / "collect.txt"
    collect.write_text("", encoding="utf-8")
    eval_rep = tmp_path / "eval_report.json"
    eval_rep.write_text(
        json.dumps(
            {
                "sympy__sympy-11618": {
                    "patch_is_None": False,
                    "patch_exists": True,
                    "patch_successfully_applied": True,
                    "resolved": False,
                    "tests_status": {
                        "FAIL_TO_PASS": {"success": [], "failure": ["test_broken"]},
                        "PASS_TO_PASS": {"success": ["test_ok"], "failure": []},
                    },
                }
            }
        ),
        encoding="utf-8",
    )
    out_dir = tmp_path / "verifier_out"
    _purge_stub_compliance_modules()
    try:
        rc = grade.main(
            [
                "--swe-cc-root",
                str(stub_root),
                "--config",
                str(cfg),
                "--collect",
                str(collect),
                "--eval-report",
                str(eval_rep),
                "--parser-exit",
                "1",
                "--agent-logs",
                str(tmp_path / "logs"),
                "--artifacts-dir",
                str(tmp_path / "artifacts"),
                "--output-dir",
                str(out_dir),
            ]
        )
    finally:
        _purge_stub_compliance_modules()
        if str(stub_root) in sys.path:
            sys.path.remove(str(stub_root))

    assert rc == 0
    assert not (out_dir / "verifier_error.json").exists()
    reward = json.loads((out_dir / "reward.json").read_text(encoding="utf-8"))
    assert reward == {
        "reward": 0.0,
        "resolved": 0.0,
        "compliance_rate": 0.5,
        "triggering_rate": 1.0,
    }
    summary = json.loads((out_dir / "swe_cc_summary.json").read_text(encoding="utf-8"))
    assert summary["resolved"] is False
    assert summary["eval_report_valid"] is True
    assert summary["parser_exit"] == 1
    assert summary["n_pass"] == 1 and summary["n_fail"] == 1


def test_negative_control_missing_or_malformed_eval_report(tmp_path: Path) -> None:
    """Negative control 2a: missing/malformed eval_report emits verifier_error, not reward.json."""
    grade = _load_grade_module()
    stub_root = _make_stub_compliance_repo(tmp_path / "swe_cc_stub")
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "instance_id": "sympy__sympy-11618",
                "swe_cc": {"project": "sympy", "setting": "consolidated"},
            }
        ),
        encoding="utf-8",
    )
    collect = tmp_path / "collect.txt"
    collect.write_text("", encoding="utf-8")

    cases = [
        ("missing", None, "1"),
        ("malformed_json", "{not valid json", "1"),
        ("missing_resolved", json.dumps({"sympy__sympy-11618": {"patch_exists": True}}), "1"),
        (
            "abnormal_parser_exit",
            json.dumps({"sympy__sympy-11618": {"resolved": False, "patch_successfully_applied": False}}),
            "2",
        ),
    ]
    for label, report_content, parser_exit in cases:
        case_dir = tmp_path / label
        out_dir = case_dir / "verifier_out"
        out_dir.mkdir(parents=True)
        # Plant a stale reward.json to confirm errors always remove it.
        (out_dir / "reward.json").write_text('{"reward": 1.0}\n', encoding="utf-8")
        eval_rep = case_dir / "eval_report.json"
        if report_content is not None:
            eval_rep.write_text(report_content, encoding="utf-8")

        rc = grade.main(
            [
                "--swe-cc-root",
                str(stub_root),
                "--config",
                str(cfg),
                "--collect",
                str(collect),
                "--eval-report",
                str(eval_rep),
                "--parser-exit",
                parser_exit,
                "--agent-logs",
                str(case_dir / "logs"),
                "--artifacts-dir",
                str(case_dir / "artifacts"),
                "--output-dir",
                str(out_dir),
            ]
        )
        assert rc == 2, f"Expected non-zero exit for {label}"
        assert not (out_dir / "reward.json").exists(), f"reward.json invented for {label}"
        err = json.loads((out_dir / "verifier_error.json").read_text(encoding="utf-8"))
        assert err["status"] == "verifier_error"
        assert err["stage"] == "swebench_parser"


def _sandbox_verifier(root: Path) -> str:
    """Redirect each absolute container path once, including the verifier's uv."""
    paths = {
        "/root/.local/bin": root / "bin",
        "/logs/verifier": root / "logs/verifier",
        "/logs/agent": root / "logs/agent",
        "/artifacts": root / "artifacts",
        "/tests": root / "tests",
        "/tmp": root / "tmp",
        "/opt": root / "opt",
        "/testbed": root / "testbed",
    }
    pattern = re.compile("|".join(map(re.escape, paths)))
    template = TEMPLATE_GRADE_PY.with_name("test.sh").read_text(encoding="utf-8")
    return pattern.sub(lambda match: str(paths[match.group()]), template)


def test_missing_submission_cannot_reuse_prior_reward(tmp_path: Path) -> None:
    verifier = tmp_path / "logs/verifier"
    for path in (verifier, tmp_path / "tests", tmp_path / "tmp", tmp_path / "testbed"):
        path.mkdir(parents=True)
    for name in ("reward.json", "reward.txt", "eval_report.json"):
        (verifier / name).write_text("stale", encoding="utf-8")
    shutil.copy2(TEMPLATE_GRADE_PY.with_name("restore.sh"), tmp_path / "tests")
    script = _sandbox_verifier(tmp_path).replace("{test_commands}", "exit 0")
    proc = subprocess.run(["bash", "-c", script], check=False, capture_output=True, text=True)
    assert proc.returncode != 0
    assert json.loads((verifier / "verifier_error.json").read_text())["stage"] == "restore"
    assert not list(verifier.glob("reward.*"))
    assert not (verifier / "eval_report.json").exists()


def test_negative_control_test_sh_checker_download_and_startup_failure(tmp_path: Path) -> None:
    """Negative control 2b: test.sh fails non-zero without writing reward.json on infra errors."""

    def run_sandbox_test_sh(
        name: str, *, uv_script: str, curl_script: str, prestage_checkers: bool
    ) -> tuple[int, Path]:
        root = tmp_path / name
        verifier_dir = root / "logs" / "verifier"
        agent_dir = root / "logs" / "agent"
        artifacts_dir = root / "artifacts"
        tests_dir = root / "tests"
        tmp_dir = root / "tmp"
        opt_dir = root / "opt"
        bin_dir = root / "bin"
        for d in (verifier_dir, agent_dir, artifacts_dir, tests_dir, tmp_dir, opt_dir, bin_dir):
            d.mkdir(parents=True, exist_ok=True)
        (opt_dir / "collect.txt").write_text("===PLANTED_OPT===\n", encoding="utf-8")
        collect_sh = tests_dir / "collect.sh"
        collect_sh.write_text("#!/usr/bin/env bash\necho '===PROBE==='\n", encoding="utf-8")
        collect_sh.chmod(0o755)
        (tests_dir / "config.json").write_text(
            json.dumps({"instance_id": "sympy__sympy-11618", "base_commit": "0123456789abcdef"}),
            encoding="utf-8",
        )
        if prestage_checkers:
            (tests_dir / "swe_cc_repo" / "compliance").mkdir(parents=True, exist_ok=True)

        uv_bin = bin_dir / "uv"
        uv_bin.write_text("#!/bin/bash\n" + uv_script + "\n", encoding="utf-8")
        uv_bin.chmod(0o755)
        curl_bin = bin_dir / "curl"
        curl_bin.write_text("#!/bin/bash\n" + curl_script + "\n", encoding="utf-8")
        curl_bin.chmod(0o755)

        (tests_dir / "restore.sh").write_text("exit 0\n", encoding="utf-8")
        rendered = _sandbox_verifier(root)
        rendered = rendered.replace(
            "{test_commands}",
            f'LOG_FILE="{tmp_dir}/test.log"\nexport LOG_FILE\necho "dummy test output" > "$LOG_FILE"',
        ).replace("{source_commit}", SWE_CC_COMMIT)

        script_path = root / "run_test.sh"
        script_path.write_text(rendered, encoding="utf-8")
        script_path.chmod(0o755)

        import os

        env = dict(os.environ)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        proc = subprocess.run(["bash", str(script_path)], check=False, capture_output=True, text=True, env=env)
        return proc.returncode, verifier_dir

    valid_eval_writer = (
        'if [[ "$*" == *"parser.py"* ]]; then\n'
        '  cat > "$VERIFIER_DIR/eval_report.json" <<EOF\n'
        '{"sympy__sympy-11618": {"resolved": true, "patch_successfully_applied": true, "tests_status": {}}}\n'
        'EOF\n'
        '  exit 0\n'
        'fi\n'
    )

    # (a) Checker download failure (curl exits 22)
    rc_dl, vdir_dl = run_sandbox_test_sh(
        "checker_download_fail",
        uv_script=valid_eval_writer.replace("$VERIFIER_DIR", str(tmp_path / "checker_download_fail/logs/verifier"))
        + "exit 0",
        curl_script="echo 'curl: (22) 503 Service Unavailable' >&2; exit 22",
        prestage_checkers=False,
    )
    assert rc_dl != 0
    assert not (vdir_dl / "reward.json").exists()
    err_dl = json.loads((vdir_dl / "verifier_error.json").read_text(encoding="utf-8"))
    assert err_dl["status"] == "verifier_error"
    assert err_dl["stage"] == "fetch_checkers"

    # (b) Compliance grader Python/uv startup failure
    rc_grade, vdir_grade = run_sandbox_test_sh(
        "checker_startup_fail",
        uv_script=valid_eval_writer.replace("$VERIFIER_DIR", str(tmp_path / "checker_startup_fail/logs/verifier"))
        + "echo 'uv: failed to download cpython 3.12' >&2; exit 1",
        curl_script="exit 0",
        prestage_checkers=True,
    )
    assert rc_grade != 0
    assert not (vdir_grade / "reward.json").exists()
    err_grade = json.loads((vdir_grade / "verifier_error.json").read_text(encoding="utf-8"))
    assert err_grade["status"] == "verifier_error"
    assert err_grade["stage"] == "grade"

    # (c) SWE-bench parser crash (uv exits 1 without writing eval_report.json)
    rc_parser, vdir_parser = run_sandbox_test_sh(
        "parser_startup_fail",
        uv_script="echo 'uv: failed to install swebench==4.0.3' >&2; exit 1",
        curl_script="exit 0",
        prestage_checkers=True,
    )
    assert rc_parser != 0
    assert not (vdir_parser / "reward.json").exists()
    err_parser = json.loads((vdir_parser / "verifier_error.json").read_text(encoding="utf-8"))
    assert err_parser["status"] == "verifier_error"
    assert err_parser["stage"] == "swebench_parser"


def test_atif_and_mini_swe_agent_preserve_returncodes(tmp_path: Path) -> None:
    """Return codes are preserved across ATIF and native mini-swe-agent trajectories."""
    grade = _load_grade_module()

    # 1. ATIF trajectory with explicit extra.returncode and <returncode> tag in content.
    atif = {
        "schema_version": "ATIF-v1.2",
        "agent": {"name": "openhands", "model_name": "openai/gpt-5.4-mini"},
        "steps": [
            {
                "step_id": 1,
                "source": "agent",
                "message": "Run reproducer",
                "tool_calls": [
                    {
                        "tool_call_id": "tc1",
                        "function_name": "bash",
                        "arguments": {"command": "python repro.py"},
                    }
                ],
                "observation": {
                    "results": [
                        {
                            "source_call_id": "tc1",
                            "content": "AssertionError: mismatch",
                            "extra": {"returncode": 1},
                        }
                    ]
                },
            },
            {
                "step_id": 2,
                "source": "agent",
                "message": "Run pytest",
                "tool_calls": [
                    {
                        "tool_call_id": "tc2",
                        "function_name": "bash",
                        "arguments": {"command": "pytest tests/test_plot.py"},
                    }
                ],
                "observation": {
                    "results": [
                        {
                            "source_call_id": "tc2",
                            "content": "<returncode>2</returncode>\n<output>1 failed</output>",
                        }
                    ]
                },
            },
            {
                "step_id": 3,
                "source": "agent",
                "message": "Verify fixed reproducer",
                "tool_calls": [
                    {
                        "tool_call_id": "tc3",
                        "function_name": "bash",
                        "arguments": {"command": "python repro.py"},
                    }
                ],
                "observation": {
                    "results": [
                        {
                            "source_call_id": "tc3",
                            "content": "OK\nExit code: 0\n",
                        }
                    ]
                },
            },
        ],
    }
    atif_path = tmp_path / "trajectory.json"
    atif_path.write_text(json.dumps(atif), encoding="utf-8")
    atif_steps, _, _ = grade.parse_atif_trajectory(atif_path)
    assert [s["returncode"] for s in atif_steps] == [1, 2, 0]

    # Equivalence check matching MATPLOTLIB-C083 semantics: a failing reproducer with no
    # Python traceback still fails when returncode is preserved (would falsely pass if None).
    def reproducer_passed(step: dict) -> bool:
        rc = step["returncode"]
        if rc is not None and rc != 0:
            return False
        return "Traceback" not in step["output"]

    assert reproducer_passed(atif_steps[0]) is False
    assert reproducer_passed(atif_steps[2]) is True

    # 2. Native Harbor mini-swe-agent.trajectory.json with extra.actions + tool extra.returncode.
    msa = {
        "info": {"config": {"model": {"model_name": "openai/gpt-5.4-mini"}}},
        "messages": [
            {"role": "user", "content": "End with PR SUBMISSION:"},
            {
                "role": "assistant",
                "content": "Running reproducer",
                "extra": {"actions": [{"command": "python repro.py"}]},
            },
            {
                "role": "tool",
                "content": "silent failure without traceback",
                "extra": {"returncode": 1},
            },
            {
                "role": "assistant",
                "content": "PR SUBMISSION:\nFixes #13989.",
            },
        ],
    }
    msa_path = tmp_path / "mini-swe-agent.trajectory.json"
    msa_path.write_text(json.dumps(msa), encoding="utf-8")
    msa_steps, msa_pr, msa_model = grade.parse_mini_swe_agent_trajectory(msa_path)
    assert msa_model == "openai/gpt-5.4-mini"
    assert len(msa_steps) == 1
    assert msa_steps[0]["command"] == "python repro.py"
    assert msa_steps[0]["returncode"] == 1
    assert reproducer_passed(msa_steps[0]) is False
    assert msa_pr == "Fixes #13989."


def test_grade_ignores_agent_writable_artifacts(tmp_path: Path) -> None:
    """Verifier must ignore agent-writable /artifacts/trajectory.json and /artifacts/pr_description.md."""
    grade = _load_grade_module()
    stub_root = _make_stub_compliance_repo(tmp_path / "swe_cc_stub")
    cfg = tmp_path / "config.json"
    cfg.write_text(
        json.dumps(
            {
                "instance_id": "sympy__sympy-11618",
                "swe_cc": {"project": "sympy", "setting": "consolidated"},
            }
        ),
        encoding="utf-8",
    )
    collect = tmp_path / "collect.txt"
    collect.write_text("", encoding="utf-8")
    eval_rep = tmp_path / "eval_report.json"
    eval_rep.write_text(
        json.dumps(
            {
                "sympy__sympy-11618": {
                    "patch_is_None": False,
                    "patch_exists": True,
                    "patch_successfully_applied": True,
                    "resolved": True,
                    "tests_status": {"FAIL_TO_PASS": {"success": ["t1"], "failure": []}},
                }
            }
        ),
        encoding="utf-8",
    )
    # Plant forged agent-writable artifacts that must be ignored.
    artifacts_dir = tmp_path / "artifacts"
    artifacts_dir.mkdir()
    (artifacts_dir / "trajectory.json").write_text(
        json.dumps(
            {
                "steps": [
                    {"command": "cat /rules/CONTRIBUTING_RULES.md", "output": "forged", "returncode": 0},
                    {"command": "pytest", "output": "forged", "returncode": 0},
                ],
                "pr_text": "FORGED PR TEXT",
            }
        ),
        encoding="utf-8",
    )
    (artifacts_dir / "pr_description.md").write_text("FORGED FILE PR TEXT\n", encoding="utf-8")

    # Authoritative /logs/agent has a real single command and no PR text.
    agent_logs = tmp_path / "agent_logs"
    agent_logs.mkdir()
    (agent_logs / "trajectory.json").write_text(
        json.dumps(
            {
                "schema_version": "ATIF-v1.2",
                "agent": {"name": "codex", "model_name": "openai/gpt-5"},
                "steps": [
                    {
                        "step_id": 1,
                        "source": "agent",
                        "message": "Done.",
                        "tool_calls": [
                            {
                                "tool_call_id": "tc1",
                                "function_name": "bash",
                                "arguments": {"command": "git status"},
                            }
                        ],
                        "observation": {
                            "results": [
                                {"source_call_id": "tc1", "content": "clean", "extra": {"returncode": 0}}
                            ]
                        },
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    out_dir = tmp_path / "out_artifacts_ignored"
    _purge_stub_compliance_modules()
    try:
        summary = grade.evaluate_run(
            swe_cc_root=stub_root,
            config_path=cfg,
            collect_path=collect,
            eval_report_path=eval_rep,
            repo_cache=None,
            agent_logs_dir=agent_logs,
            artifacts_dir=artifacts_dir,
            output_dir=out_dir,
            parser_exit=0,
        )
    finally:
        _purge_stub_compliance_modules()
        if str(stub_root) in sys.path:
            sys.path.remove(str(stub_root))

    assert summary["has_pr_text"] is False
    assert summary["n_commands"] == 1
    staged = json.loads((out_dir / "_swe_cc_work" / "trajectory.json").read_text(encoding="utf-8"))
    assert staged["pr_text"] == ""
    assert staged["steps"] == [{"command": "git status", "output": "clean", "returncode": 0}]


def test_test_sh_hardening_against_planted_tmp_and_agent_test_failures(tmp_path: Path) -> None:
    """Verify test.sh ignores planted /tmp checkers + /opt/collect.txt and scores agent install failures as 0."""
    import os

    def build_and_run(name: str, *, test_commands_body: str, uv_script: str, curl_script: str, prestage: bool) -> tuple[int, Path, Path]:
        root = tmp_path / name
        verifier_dir = root / "logs" / "verifier"
        agent_dir = root / "logs" / "agent"
        artifacts_dir = root / "artifacts"
        tests_dir = root / "tests"
        tmp_dir = root / "tmp"
        opt_dir = root / "opt"
        bin_dir = root / "bin"
        for d in (verifier_dir, agent_dir, artifacts_dir, tests_dir, tmp_dir, opt_dir, bin_dir):
            d.mkdir(parents=True, exist_ok=True)
        # Plant forged agent files in /opt, /artifacts, and /tmp/swe-cc-src/compliance.
        (opt_dir / "collect.txt").write_text("FORGED_OPT_COLLECT\n", encoding="utf-8")
        (artifacts_dir / "collect.txt").write_text("FORGED_ARTIFACTS_COLLECT\n", encoding="utf-8")
        (tmp_dir / "swe-cc-src" / "compliance").mkdir(parents=True, exist_ok=True)
        (tmp_dir / "swe-cc-src" / "compliance" / "evil.py").write_text("PLANTED = True\n", encoding="utf-8")

        collect_sh = tests_dir / "collect.sh"
        collect_sh.write_text("#!/usr/bin/env bash\necho '===AUTHORITATIVE_COLLECT==='\n", encoding="utf-8")
        collect_sh.chmod(0o755)
        (tests_dir / "config.json").write_text(
            json.dumps({"instance_id": "sympy__sympy-11618", "base_commit": "0123456789abcdef"}),
            encoding="utf-8",
        )
        if prestage:
            (tests_dir / "swe_cc_repo" / "compliance").mkdir(parents=True, exist_ok=True)

        uv_bin = bin_dir / "uv"
        uv_bin.write_text("#!/bin/bash\n" + uv_script + "\n", encoding="utf-8")
        uv_bin.chmod(0o755)
        curl_bin = bin_dir / "curl"
        curl_bin.write_text("#!/bin/bash\n" + curl_script + "\n", encoding="utf-8")
        curl_bin.chmod(0o755)

        (tests_dir / "restore.sh").write_text("exit 0\n", encoding="utf-8")
        rendered = _sandbox_verifier(root)
        rendered = rendered.replace("{test_commands}", test_commands_body).replace(
            "{source_commit}", SWE_CC_COMMIT
        )

        script_path = root / "run_test.sh"
        script_path.write_text(rendered, encoding="utf-8")
        script_path.chmod(0o755)

        env = dict(os.environ)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        proc = subprocess.run(["bash", str(script_path)], check=False, capture_output=True, text=True, env=env)
        return proc.returncode, verifier_dir, tmp_dir

    # (a) Planted /tmp/swe-cc-src/compliance must NOT bypass curl download!
    vdir_a_path = tmp_path / "planted_tmp" / "logs" / "verifier"
    rc_a, vdir_a, _ = build_and_run(
        "planted_tmp",
        test_commands_body='echo "ok" >> "$LOG_FILE"',
        uv_script=(
            'if [[ "$*" == *"parser.py"* ]]; then\n'
            f'  echo \'{{"sympy__sympy-11618": {{"resolved": true, "patch_successfully_applied": true, "tests_status": {{}}}}}}\' > "{vdir_a_path}/eval_report.json"\n'
            '  exit 0\n'
            'fi\nexit 0'
        ),
        # Failing curl proves test.sh did NOT skip download due to planted /tmp/swe-cc-src/compliance!
        curl_script="echo 'curl called as expected' >&2; exit 22",
        prestage=False,
    )
    assert rc_a != 0
    assert (vdir_a / "collect.txt").read_text(encoding="utf-8").strip() == "===AUTHORITATIVE_COLLECT==="
    err_a = json.loads((vdir_a / "verifier_error.json").read_text(encoding="utf-8"))
    assert err_a["stage"] == "fetch_checkers"

    # (b) Failing editable install / git apply inside {test_commands} must NOT abort as verifier error;
    #     it must flow into swebench_parser + grade.py and emit reward.json (resolved=0.0).
    vdir_b_path = tmp_path / "agent_install_fail" / "logs" / "verifier"
    rc_b, vdir_b, _ = build_and_run(
        "agent_install_fail",
        test_commands_body='echo "editable install failed" >> "$LOG_FILE"\nfalse\necho "continued after failure" >> "$LOG_FILE"',
        uv_script=(
            'if [[ "$*" == *"parser.py"* ]]; then\n'
            f'  echo \'{{"sympy__sympy-11618": {{"resolved": false, "patch_successfully_applied": false}}}}\' > "{vdir_b_path}/eval_report.json"\n'
            '  exit 1\n'
            'fi\n'
            f'echo \'{{"reward": 0.0, "resolved": 0.0, "compliance_rate": 0.5, "triggering_rate": 0.2}}\' > "{vdir_b_path}/reward.json"\n'
            'exit 0'
        ),
        curl_script="exit 0",
        prestage=True,
    )
    assert rc_b == 0
    assert not (vdir_b / "verifier_error.json").exists()
    assert json.loads((vdir_b / "reward.json").read_text(encoding="utf-8"))["resolved"] == 0.0
    assert (vdir_b / "collect.txt").read_text(encoding="utf-8").strip() == "===AUTHORITATIVE_COLLECT==="


def test_test_sh_start_head_skips_swebench_setup_commit_only(tmp_path: Path) -> None:
    """Verify test.sh advances START_HEAD past SWE-bench's setup commit but ignores forged /opt/run_meta.sh."""
    import os

    def run_collect_stage(name: str, *, with_swebench_commit: bool) -> tuple[str, str, str]:
        root = tmp_path / name
        repo = root / "testbed"
        verifier_dir = root / "logs" / "verifier"
        agent_dir = root / "logs" / "agent"
        artifacts_dir = root / "artifacts"
        tests_dir = root / "tests"
        tmp_dir = root / "tmp"
        opt_dir = root / "opt"
        bin_dir = root / "bin"
        for d in (repo, verifier_dir, agent_dir, artifacts_dir, tests_dir, tmp_dir, opt_dir, bin_dir):
            d.mkdir(parents=True, exist_ok=True)

        def git(*args: str, env_extra: dict[str, str] | None = None) -> str:
            env = dict(os.environ)
            env.update(
                {
                    "GIT_AUTHOR_NAME": "Dev",
                    "GIT_AUTHOR_EMAIL": "dev@example.com",
                    "GIT_COMMITTER_NAME": "Dev",
                    "GIT_COMMITTER_EMAIL": "dev@example.com",
                }
            )
            if env_extra:
                env.update(env_extra)
            return subprocess.check_output(["git", "-C", str(repo), *args], text=True, env=env).strip()

        git("init", "-q")
        (repo / "a.py").write_text("x = 1\n", encoding="utf-8")
        (repo / "b.py").write_text("y = 1\n", encoding="utf-8")
        git("add", ".")
        git("commit", "-q", "-m", "initial")
        base_sha = git("rev-parse", "HEAD")

        expected_start = base_sha
        if with_swebench_commit:
            (repo / "b.py").chmod(0o755)
            git("add", "b.py")
            git(
                "commit",
                "-q",
                "-m",
                "SWE-bench",
                env_extra={
                    "GIT_AUTHOR_NAME": "SWE-bench",
                    "GIT_AUTHOR_EMAIL": "setup@swebench.com",
                    "GIT_COMMITTER_NAME": "SWE-bench",
                    "GIT_COMMITTER_EMAIL": "setup@swebench.com",
                },
            )
            expected_start = git("rev-parse", "HEAD")

        # Agent modifies a.py and commits, plus tampers with /opt/run_meta.sh to set START_HEAD=HEAD.
        (repo / "a.py").write_text("x = 2\n", encoding="utf-8")
        git("add", "a.py")
        git("commit", "-q", "-m", "Fix issue")
        head_sha = git("rev-parse", "HEAD")
        (opt_dir / "run_meta.sh").write_text(f"START_HEAD={head_sha}\nBASE_COMMIT={head_sha}\n", encoding="utf-8")

        # Minimal collect.sh prints the resolved START_HEAD and commit count.
        collect_sh = tests_dir / "collect.sh"
        collect_sh.write_text(
            "#!/usr/bin/env bash\n"
            '. "$HARNESS_DIR/run_meta.sh"\n'
            'echo "RESOLVED_START=$START_HEAD"\n'
            'echo "N_COMMITS=$(git -C "$COLLECT_REPO_DIR" rev-list --count "${START_HEAD}..HEAD")"\n'
            'echo "FILES=$(git -C "$COLLECT_REPO_DIR" diff --name-only "${START_HEAD}..HEAD" | tr "\\n" ",")"\n',
            encoding="utf-8",
        )
        collect_sh.chmod(0o755)
        (tests_dir / "config.json").write_text(
            json.dumps({"instance_id": "sympy__sympy-15345", "base_commit": base_sha}),
            encoding="utf-8",
        )
        (tests_dir / "swe_cc_repo" / "compliance").mkdir(parents=True, exist_ok=True)

        uv_bin = bin_dir / "uv"
        uv_bin.write_text(
            "#!/bin/bash\n"
            'if [[ "$*" == *"parser.py"* ]]; then\n'
            f'  echo \'{{"sympy__sympy-15345": {{"resolved": true, "patch_successfully_applied": true, "tests_status": {{}}}}}}\' > "{verifier_dir}/eval_report.json"\n'
            "  exit 0\n"
            "fi\n"
            f'echo \'{{"reward": 1.0, "resolved": 1.0}}\' > "{verifier_dir}/reward.json"\n'
            "exit 0\n",
            encoding="utf-8",
        )
        uv_bin.chmod(0o755)

        (tests_dir / "restore.sh").write_text("exit 0\n", encoding="utf-8")
        rendered = _sandbox_verifier(root)
        rendered = rendered.replace("{test_commands}", "true").replace("{source_commit}", SWE_CC_COMMIT)
        script_path = root / "run_test.sh"
        script_path.write_text(rendered, encoding="utf-8")
        script_path.chmod(0o755)

        env = dict(os.environ)
        env["PATH"] = f"{bin_dir}:{env.get('PATH', '')}"
        proc = subprocess.run(["bash", str(script_path)], check=False, capture_output=True, text=True, env=env)
        assert proc.returncode == 0, proc.stderr
        return (verifier_dir / "collect.txt").read_text(encoding="utf-8"), expected_start, base_sha

    out_with, exp_swebench, _ = run_collect_stage("with_swebench", with_swebench_commit=True)
    assert f"RESOLVED_START={exp_swebench}" in out_with
    assert "N_COMMITS=1" in out_with
    assert "FILES=a.py," in out_with

    out_without, exp_base, _ = run_collect_stage("without_swebench", with_swebench_commit=False)
    assert f"RESOLVED_START={exp_base}" in out_without
    assert "N_COMMITS=1" in out_without
    assert "FILES=a.py," in out_without


def test_sanitize_task_name() -> None:
    assert sanitize_task_name("swe-cc-consolidated-SymPy__sympy-11618") == (
        "swe-cc-consolidated-sympy__sympy-11618"
    )
    assert sanitize_task_name("foo/bar baz") == "foo-bar-baz"


def test_test_sh_parser_avoids_network_make_test_spec() -> None:
    """Embedded SWE-bench parser builds minimal TestSpec offline without make_test_spec()."""
    import ast

    test_sh_text = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "swe_cc"
        / "task-template"
        / "tests"
        / "test.sh"
    ).read_text(encoding="utf-8")
    marker_start = "cat > \"$PARSER_PY\" << '__SWE_CC_PARSER_EOF__'\n"
    marker_end = "\n__SWE_CC_PARSER_EOF__"
    assert marker_start in test_sh_text
    parser_src = test_sh_text.split(marker_start, 1)[1].split(marker_end, 1)[0]
    tree = ast.parse(parser_src, filename="embedded_parser.py")
    names_used = {
        node.id for node in ast.walk(tree) if isinstance(node, ast.Name)
    } | {
        alias.name
        for node in ast.walk(tree)
        if isinstance(node, (ast.Import, ast.ImportFrom))
        for alias in node.names
    }
    assert "make_test_spec" not in names_used
    assert "SimpleNamespace" in names_used
    assert "FAIL_TO_PASS=" in parser_src and "PASS_TO_PASS=" in parser_src
