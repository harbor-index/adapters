"""agentif-parity: the upstream runtime, the budget projection and the run report (all free)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from agentif.adapter import UPSTREAM_COMMIT, UPSTREAM_DIR, sha256_file, split_task_ids, verify_export
from agentif.parity import (
    JUDGE_NAME,
    MANIFEST,
    RUN_SCRIPT,
    SOLVER_CONFIG,
    budget,
    prepare_upstream,
    report,
    workload,
)


@pytest.fixture(scope="module")
def runtime(upstream_checkout, tmp_path_factory):
    path = tmp_path_factory.mktemp("rt") / "AgentIF"
    prepare_upstream(upstream_checkout, path, "parity")
    return path


def test_runtime_is_a_clean_clone_plus_overlays(runtime, upstream_checkout, records):
    assert (
        subprocess.check_output(["git", "-C", str(runtime), "rev-parse", "HEAD"], text=True).strip()
        == UPSTREAM_COMMIT
    )
    status = subprocess.check_output(
        ["git", "-C", str(runtime), "status", "--porcelain", "--untracked-files=all"], text=True
    )
    added = sorted(line[3:] for line in status.splitlines())
    assert added == sorted(
        [
            MANIFEST,
            RUN_SCRIPT,
            "configs/deepseek-v4.1-flash.yaml",
            "data/agentif-parity.ids.json",
            "data/agentif-parity/eval.json",
            f"judge_configs/{JUDGE_NAME}.yaml",
        ]
    )  # nothing upstream is modified, only files added
    assert not (runtime / ".env").exists()
    assert (runtime / "configs" / "deepseek-v4.1-flash.yaml").read_bytes() == SOLVER_CONFIG.read_bytes()
    assert (
        verify_export(
            runtime / "data" / "agentif-parity", runtime / "data" / "agentif-parity.ids.json", records
        )
        == []
    )
    # The checkout it came from is untouched.
    assert (
        subprocess.check_output(["git", "-C", str(upstream_checkout), "status", "--porcelain"], text=True)
        == ""
    )


def test_judge_copy_differs_only_in_name_and_workers(runtime):
    original = yaml.safe_load((UPSTREAM_DIR / "judge_gpt-5.6-luna.yaml").read_text())
    copy = yaml.safe_load((runtime / "judge_configs" / f"{JUDGE_NAME}.yaml").read_text())
    diff = {
        k: (original.get(k), copy.get(k))
        for k in original.keys() | copy.keys()
        if original.get(k) != copy.get(k)
    }
    assert diff == {"name": ("gpt-5.6-luna", JUDGE_NAME), "num_workers": (8, 1)}
    assert (copy["temperature"], copy["reasoning_effort"], copy["max_tokens"]) == (1.0, "medium", 8192)
    assert sha256_file(runtime / "judge_configs" / "gpt-5.6-luna.yaml") == sha256_file(
        UPSTREAM_DIR / "judge_gpt-5.6-luna.yaml"
    )


def test_refuses_dirty_checkout_and_existing_runtime(runtime, upstream_checkout, tmp_path):
    with pytest.raises(SystemExit, match="already exists"):
        prepare_upstream(upstream_checkout, runtime, "parity")
    with pytest.raises(SystemExit, match="local changes"):
        prepare_upstream(runtime, tmp_path / "x", "parity")  # the runtime itself has added files


def test_upstream_dry_run_plans_exactly_three_jobs(runtime):
    """The actual upstream command (run.sh -> batch_eval.py --dry-run): one model, one mode,
    three runs, the one-worker judge, the split's input and results. No request is made."""
    env = {k: v for k, v in os.environ.items() if not k.endswith("API_KEY")}
    env["PATH"] = f"{Path(sys.executable).parent}{os.pathsep}{env['PATH']}"
    env.update(
        MODEL_API_KEY="dummy-model-key",
        OPENAI_API_KEY="dummy-judge-key",
        MODEL_BASE_URL="http://127.0.0.1:9/v1",
        OPENAI_BASE_URL="http://127.0.0.1:9/v1",
    )
    out = subprocess.run(
        ["bash", RUN_SCRIPT, "3", "--dry-run"],
        cwd=runtime,
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert out.returncode == 0, out.stdout + out.stderr
    commands = [line.split("$ ", 1)[1] for line in out.stdout.splitlines() if "] $ " in line]
    predictions = [c for c in commands if "0.prediction_api.py" in c]
    evaluations = [c for c in commands if "1.evaluation_api.py" in c]
    assert len(predictions) == 3 and len(evaluations) == 3 and len(commands) == 6
    for run, cmd in enumerate(predictions, 1):
        assert "--llm_backbone deepseek-flash" in cmd and "--input_dir data/agentif-parity" in cmd
        assert f"results/agentif-parity/prediction/deepseek-v4.1-flash__thinking/run{run}" in cmd
        assert "--temperature 1.0" in cmd and "--max_tokens 32768" in cmd and "--top_p 0.95" in cmd
        assert "--no_cache" in cmd and "dummy-model-key" not in cmd  # upstream redacts keys
    for cmd in evaluations:
        assert "--llm_backbone gpt-5.6-luna" in cmd and "--num_workers 1" in cmd
        assert (
            "--reasoning_effort medium" in cmd and "--temperature 1.0" in cmd and "--max_tokens 8192" in cmd
        )
        assert "--reference_file data/agentif-parity/eval.json" in cmd
    assert (
        len({c.split("--cache ")[1].split()[0] for c in commands}) == 6
    )  # a cache file per side, stage and run


def test_run_script_refuses_a_dotenv(runtime):
    (runtime / ".env").write_text("OPENAI_API_KEY=should-never-be-read\n")
    try:
        out = subprocess.run(
            ["bash", RUN_SCRIPT, "1", "--dry-run"], cwd=runtime, capture_output=True, text=True, check=False
        )
        assert out.returncode == 2 and ".env" in out.stderr
    finally:
        (runtime / ".env").unlink()


def test_budget_reproduces_the_proposal(records):
    work = workload(records, "parity", 3)
    assert work["solver_requests"] == 300 and work["task_runs_per_side"] == 150
    assert work["declared_llm_steps_per_pass"] == 613 and work["declared_judge_steps"] == 3678
    assert work["declared_conditional_llm_steps_per_pass"] == 178 and work["code_only_tasks"] == 4
    est = budget(work)["estimates"]
    assert est["lower"]["total_usd"] == 2.84
    assert est["working"]["total_usd"] == 4.82
    assert est["higher"]["total_usd"] == 9.21 and est["higher"]["with_contingency_usd"] == 11.52
    sanity = budget(workload(records, "sanity", 1))["estimates"]["working"]["total_usd"]
    assert 0 < sanity < 1.0


def accuracy(csr, isr, n=50, judge_null=0):
    return {
        "CSR": {"accuracy": csr, "correct": 0, "total": 0},
        "ISR": {"accuracy": isr, "correct": 0, "total": 0},
        "failure_stats": {
            "total_instructions": n,
            "judge_null": {"null_constraints": judge_null},
            "prediction_null": {"null_instructions": 0},
        },
    }


def harbor_summary(csr, isr, complete=True, expected=50):
    return {
        "expected_tasks": expected,
        "complete": complete,
        "incomplete_reasons": [] if complete else ["1 expected task(s) have no trial"],
        "official_pooled": {"CSR": {"accuracy": csr}, "ISR": {"accuracy": isr}},
    }


def write_all(tmp_path, items, prefix):
    paths = []
    for n, item in enumerate(items):
        path = tmp_path / f"{prefix}{n}.json"
        path.write_text(json.dumps(item))
        paths.append(path)
    return paths


def test_report_sem_and_inclusive_overlap(tmp_path):
    up = write_all(tmp_path, [accuracy(0.60, 0.20), accuracy(0.62, 0.22), accuracy(0.64, 0.24)], "u")
    hb = write_all(
        tmp_path, [harbor_summary(0.64, 0.30), harbor_summary(0.66, 0.32), harbor_summary(0.68, 0.34)], "h"
    )
    out = report(up, hb, "parity")
    csr, isr = out["metrics"]["CSR"], out["metrics"]["ISR"]
    assert csr["original"]["runs"] == pytest.approx([60.0, 62.0, 64.0])
    assert csr["original"]["mean"] == pytest.approx(62.0)
    assert csr["original"]["sem"] == pytest.approx(2 / 3**0.5)  # stdev 2, n 3
    assert csr["original"]["formatted"] == "62.00 ± 1.15"
    assert csr["ranges_overlap"] is True  # 64 == 64 counts (inclusive)
    assert isr["ranges_overlap"] is False  # 20-24 vs 30-34
    assert out["incomplete"] == []


def test_report_flags_incomplete_runs(tmp_path):
    up = write_all(
        tmp_path, [accuracy(0.6, 0.2), accuracy(0.6, 0.2, judge_null=3), accuracy(0.6, 0.2, n=49)], "u"
    )
    hb = write_all(
        tmp_path,
        [harbor_summary(0.6, 0.2), harbor_summary(0.6, 0.2, complete=False), harbor_summary(0.6, 0.2)],
        "h",
    )
    out = report(up, hb, "parity")
    assert len(out["incomplete"]) == 3
    assert any("judge-failed" in f for r in out["original_runs"] for f in r["flags"])


def test_parity_split_ids_are_shared_by_everything():
    """Generation, export, the upstream runtime and aggregation all read split_task_ids."""
    from agentif import adapter, aggregate, parity

    assert aggregate.split_task_ids is adapter.split_task_ids is parity.split_task_ids
    assert len(split_task_ids("parity")) == 50


def test_harbor_job_uses_the_shared_solver_config():
    root = Path(__file__).resolve().parents[3]  # the adapters repository
    job = yaml.safe_load((root / "src" / "agentif" / "run_agentif_parity.yaml").read_text())
    (agent,) = job["agents"]
    assert agent["import_path"] == "agentif.direct_agent:AgentIFDirectAgent"
    assert (root / agent["kwargs"]["model_config"]).resolve() == SOLVER_CONFIG.resolve()
    assert agent["kwargs"]["mode"] == "thinking" and job["n_attempts"] == 1
    assert job["datasets"] == [{"path": "datasets/agentif-parity"}]
