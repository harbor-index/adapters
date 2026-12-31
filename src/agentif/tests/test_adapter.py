"""Task generation: coverage, naming, determinism, file contract and hidden grading data."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest
from harbor.models.task.config import TaskConfig

from agentif.adapter import (
    EXPECTED_TASKS,
    ORACLE_MISSING_MARKER,
    UPSTREAM_BACKOFF_SEC,
    AgentIFAdapter,
    SelectionError,
    count_steps,
    render_conversation,
    sha256_file,
    split_task_ids,
    task_id_for,
    tree_digest,
    verifier_timeout_sec,
    verify_export,
)

REQUIRED = ["task.toml", "instruction.md", "environment/Dockerfile", "solution/solve.sh", "tests/test.sh"]


def test_one_task_per_upstream_record(tasks_dir, records):
    dirs = sorted(p.name for p in tasks_dir.iterdir())
    assert len(records) == EXPECTED_TASKS
    assert dirs == [task_id_for(i) for i in range(EXPECTED_TASKS)]


def test_required_files_and_valid_task_config(tasks_dir):
    names = set()
    for task in sorted(tasks_dir.iterdir()):
        for rel in REQUIRED:
            assert (task / rel).is_file(), (task.name, rel)
        config = TaskConfig.model_validate(tomllib.loads((task / "task.toml").read_text()))
        assert config.task.name == f"thu-keg/{task.name}"
        assert re.fullmatch(r"[a-z0-9-]+/[a-z0-9-]+", config.task.name)
        assert config.verifier.environment_mode.value == "separate"
        assert config.artifacts == ["/workspace/response.txt", ORACLE_MISSING_MARKER]
        names.add(config.task.name)
    assert len(names) == EXPECTED_TASKS


def test_regeneration_is_byte_identical(tmp_path, eval_json):
    a, b = tmp_path / "a", tmp_path / "b"
    AgentIFAdapter(a, source=eval_json, limit=40).run()
    AgentIFAdapter(b, source=eval_json, limit=40).run()
    assert tree_digest(a) == tree_digest(b)


def test_cli_flags(tmp_path, eval_json):
    out = tmp_path / "out"
    assert len(AgentIFAdapter(out, source=eval_json, task_ids=["agentif-005", "agentif-549"]).run()) == 2
    assert sorted(p.name for p in out.iterdir()) == ["agentif-005", "agentif-549"]
    (out / "agentif-005" / "instruction.md").write_text("edited")
    assert AgentIFAdapter(out, source=eval_json, task_ids=["agentif-005"]).run() == []  # no overwrite
    assert (out / "agentif-005" / "instruction.md").read_text() == "edited"
    AgentIFAdapter(out, source=eval_json, task_ids=["agentif-005"], overwrite=True).run()
    assert (out / "agentif-005" / "instruction.md").read_text() != "edited"
    assert len(AgentIFAdapter(tmp_path / "lim", source=eval_json, limit=3).run()) == 3


def test_agent_sees_the_upstream_messages_unchanged(tasks_dir, records):
    for index, record in enumerate(records):
        task = tasks_dir / task_id_for(index)
        messages = json.loads((task / "environment" / "messages.json").read_text(encoding="utf-8"))
        assert messages == record["input"]
        instruction = (task / "instruction.md").read_text(encoding="utf-8")
        assert render_conversation(record["input"]) in instruction
        for message in record["input"]:
            assert message["content"] in instruction


def test_grading_data_stays_out_of_the_agent_environment(tasks_dir, records):
    for index, record in enumerate(records):
        task = tasks_dir / task_id_for(index)
        assert sorted(p.name for p in (task / "environment").iterdir()) == ["Dockerfile", "messages.json"]
        visible = (task / "instruction.md").read_text(encoding="utf-8") + (
            task / "environment" / "messages.json"
        ).read_text(encoding="utf-8")
        # Judge prompts and checker code are verifier-only.
        for constraint in record["constraints"]:
            for step in constraint["evaluation"]:
                body = step["exec"].strip()
                if len(body) > 60:
                    assert body not in visible, (task.name, constraint["id"])
        reference = json.loads((task / "tests" / "reference.json").read_text(encoding="utf-8"))
        reference.pop("_harbor")
        assert reference == record


def test_verifier_bundle_is_the_pinned_upstream_evaluator(tasks_dir):
    vendored = Path(__file__).resolve().parents[1] / "src" / "agentif" / "upstream" / "code4eval"
    for task in sorted(tasks_dir.iterdir())[::50]:
        for name in ("1.evaluation_api.py", "model.py", "cache.py"):
            assert (task / "tests" / "code4eval" / name).read_bytes() == (vendored / name).read_bytes()
        judge = json.loads((task / "tests" / "judge.json").read_text())
        assert judge == {
            "name": "gpt-5.6-luna",
            "backbone": "gpt-5.6-luna",
            "base_url": "https://api.openai.com/v1",
            "temperature": 1.0,
            "max_tokens": 8192,
            "reasoning_effort": "medium",
        }


def test_tasks_without_oracle_fail_loudly(tasks_dir):
    solve = (tasks_dir / "agentif-000" / "solution" / "solve.sh").read_text()
    assert "exit 1" in solve and "No oracle reply" in solve
    assert f": > {ORACLE_MISSING_MARKER}" in solve
    config = TaskConfig.model_validate(tomllib.loads((tasks_dir / "agentif-000" / "task.toml").read_text()))
    assert ORACLE_MISSING_MARKER in config.artifacts


def test_missing_oracle_for_an_empty_accepting_task(tmp_path, eval_json):
    """agentif-168 accepts the empty reply; without its oracle entry it must still not pass."""
    oracles = tmp_path / "oracles.json"
    oracles.write_text("{}")
    out = tmp_path / "out"
    AgentIFAdapter(out, source=eval_json, task_ids=["agentif-168"], oracle_file=oracles).run()
    assert f": > {ORACLE_MISSING_MARKER}" in (out / "agentif-168" / "solution" / "solve.sh").read_text()
    AgentIFAdapter(tmp_path / "real", source=eval_json, task_ids=["agentif-168"]).run()
    solve = (tmp_path / "real" / "agentif-168" / "solution" / "solve.sh").read_text()
    assert ORACLE_MISSING_MARKER not in solve and "base64 -d" in solve


def test_agent_phase_has_no_network(tasks_dir):
    for task in sorted(tasks_dir.iterdir())[::25]:
        config = TaskConfig.model_validate(tomllib.loads((task / "task.toml").read_text()))
        assert config.agent.network_mode.value == "no-network"
        assert config.verifier.network_mode is None  # the verifier keeps its default, to reach the judge


# ----------------------------------------------------------------------------- verifier budget


def test_verifier_timeout_policy(tasks_dir, records):
    # 3 + 6 + ... + 27 s of upstream back-off; 3 SDK requests per upstream attempt.
    assert UPSTREAM_BACKOFF_SEC == 135
    assert verifier_timeout_sec(0) == 300  # code-only (short)
    assert verifier_timeout_sec(2) == 120 + 2 * 60 + 3 * 600 + 135 == 2175
    assert verifier_timeout_sec(167) == 12075  # agentif-525 (long)
    for index, record in enumerate(records):
        n_llm, _ = count_steps(record)
        config = TaskConfig.model_validate(
            tomllib.loads((tasks_dir / task_id_for(index) / "task.toml").read_text())
        )
        assert config.verifier.timeout_sec == verifier_timeout_sec(n_llm)
        if n_llm:
            # Any judged task survives one fully stalled attempt plus the whole back-off schedule.
            assert config.verifier.timeout_sec >= 3 * 600 + 135 + 60 * n_llm
    # Conditional steps count as steps (an upper bound: a failed condition skips what follows).
    conditional = next(
        r
        for r in records
        if any(s["type"] == "llm_conditional_check" for c in r["constraints"] for s in c["evaluation"])
    )
    n_llm, _ = count_steps(conditional)
    assert n_llm == sum(
        s["type"] in ("llm", "llm_conditional_check")
        for c in conditional["constraints"]
        for s in c["evaluation"]
    )


# ----------------------------------------------------------------------------- splits

DOC_PARITY_IDS = [
    "agentif-009",
    "agentif-018",
    "agentif-020",
    "agentif-033",
    "agentif-036",
    "agentif-048",
    "agentif-073",
    "agentif-074",
    "agentif-089",
    "agentif-109",
    "agentif-111",
    "agentif-115",
    "agentif-121",
    "agentif-134",
    "agentif-168",
    "agentif-187",
    "agentif-205",
    "agentif-242",
    "agentif-269",
    "agentif-272",
    "agentif-300",
    "agentif-307",
    "agentif-316",
    "agentif-323",
    "agentif-337",
    "agentif-351",
    "agentif-367",
    "agentif-380",
    "agentif-390",
    "agentif-393",
    "agentif-421",
    "agentif-430",
    "agentif-450",
    "agentif-468",
    "agentif-488",
    "agentif-525",
    "agentif-535",
    "agentif-547",
    "agentif-574",
    "agentif-590",
    "agentif-610",
    "agentif-611",
    "agentif-630",
    "agentif-636",
    "agentif-643",
    "agentif-648",
    "agentif-655",
    "agentif-668",
    "agentif-694",
    "agentif-695",
]


def test_parity_split_is_the_documented_seeded_sample(records):
    from hashlib import sha256

    seed = "20261220"
    ids = [f"agentif-{i:03d}" for i in range(707)]
    chosen = sorted(sorted(ids, key=lambda t: sha256(f"{seed}:{t}".encode()).digest())[:50])
    assert split_task_ids("parity") == chosen == DOC_PARITY_IDS
    readme = (Path(__file__).resolve().parents[1] / "README.md").read_text()
    assert all(t in readme for t in DOC_PARITY_IDS)

    sample = [records[int(t[-3:])] for t in DOC_PARITY_IDS]
    steps = [s["type"] for r in sample for c in r["constraints"] for s in c["evaluation"]]
    code_only = [t for t, r in zip(DOC_PARITY_IDS, sample) if count_steps(r)[0] == 0]
    assert len({r.get("agent_name") for r in sample}) == 32
    assert code_only == ["agentif-168", "agentif-367", "agentif-390", "agentif-393"]
    assert sum(len(r["constraints"]) for r in sample) == 658
    assert sum(t in ("code", "code_conditional_check") for t in steps) == 349
    assert sum(t in ("llm", "llm_conditional_check") for t in steps) == 613
    assert steps.count("llm_conditional_check") == 178
    assert count_steps(records[525])[0] == 167 and "agentif-525" in DOC_PARITY_IDS


def test_sanity_split_is_a_subset_of_parity():
    sanity = split_task_ids("sanity")
    assert len(sanity) == 10 and set(sanity) < set(split_task_ids("parity"))
    assert sanity == sorted(sanity)


def test_split_generation_twice_is_identical_and_exact(tmp_path, eval_json):
    for split, n in (("parity", 50), ("sanity", 10)):
        a, b = tmp_path / f"{split}-a", tmp_path / f"{split}-b"
        AgentIFAdapter(a, source=eval_json, split=split).run()
        AgentIFAdapter(b, source=eval_json, split=split).run()
        assert sorted(p.name for p in a.iterdir()) == split_task_ids(split)
        assert len(list(a.iterdir())) == n and tree_digest(a) == tree_digest(b)
        assert AgentIFAdapter(a, source=eval_json, split=split).check_output_dir() == []


@pytest.mark.parametrize(
    "kwargs",
    [
        {"split": "parity", "task_ids": ["agentif-009"]},
        {"split": "parity", "limit": 5},
        {"split": "sanity", "limit": 1},
        {"task_ids": ["agentif-001"], "limit": 1},
        {"limit": 0},
        {"task_ids": ["agentif-707"]},
        {"task_ids": ["agentif-1"]},
        {"task_ids": ["agentif-001", "agentif-001"]},
        {"split": "smoke"},
    ],
)
def test_conflicting_or_invalid_selection_is_refused(tmp_path, eval_json, kwargs):
    with pytest.raises(SelectionError):
        AgentIFAdapter(tmp_path / "out", source=eval_json, **kwargs)


def test_cli_reports_conflicting_flags(tmp_path):
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "agentif.main",
            "--split",
            "parity",
            "--limit",
            "3",
            "--output-dir",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    assert out.returncode == 2 and "fixed sample" in out.stderr


def test_split_directory_refuses_stale_and_foreign_tasks(tmp_path, eval_json):
    out = tmp_path / "parity"
    AgentIFAdapter(out, source=eval_json, task_ids=["agentif-001"]).run()  # a full-set task
    (out / "notes.txt").write_text("unrelated")
    with pytest.raises(SelectionError, match="outside the parity split"):
        AgentIFAdapter(out, source=eval_json, split="parity").run()
    assert (out / "agentif-001").exists() and (out / "notes.txt").exists()  # nothing deleted

    shutil.rmtree(out / "agentif-001")
    AgentIFAdapter(out, source=eval_json, split="parity").run()
    assert (out / "notes.txt").exists()
    (out / "agentif-009" / "instruction.md").write_text("edited")
    with pytest.raises(SelectionError, match="--overwrite"):
        AgentIFAdapter(out, source=eval_json, split="parity").run()
    problems = AgentIFAdapter(out, source=eval_json, split="parity").check_output_dir()
    assert problems == ["stale task agentif-009 (differs from a fresh generation)"]
    AgentIFAdapter(out, source=eval_json, split="parity", overwrite=True).run()
    assert AgentIFAdapter(out, source=eval_json, split="parity").check_output_dir() == []
    shutil.rmtree(out / "agentif-695")
    assert AgentIFAdapter(out, source=eval_json, split="parity").check_output_dir() == [
        "missing task agentif-695"
    ]


def test_full_split_is_unchanged(tasks_dir):
    assert len(list(tasks_dir.iterdir())) == EXPECTED_TASKS
    assert AgentIFAdapter(tasks_dir, source=None).selected_ids() == split_task_ids("full")


# ----------------------------------------------------------------------------- upstream export


def test_upstream_export_is_isolated_and_row_exact(tmp_path, eval_json, records):
    input_dir = tmp_path / "data" / "agentif-parity"
    adapter = AgentIFAdapter(tmp_path / "unused", source=eval_json, split="parity")
    assert adapter.export_upstream(input_dir) == 50
    assert sorted(p.name for p in input_dir.iterdir()) == ["eval.json"]
    id_map = tmp_path / "data" / "agentif-parity.ids.json"
    mapping = json.loads(id_map.read_text())
    assert [t["task_id"] for t in mapping["tasks"]] == DOC_PARITY_IDS
    exported = json.loads((input_dir / "eval.json").read_text(encoding="utf-8"))
    assert exported == [records[int(t[-3:])] for t in DOC_PARITY_IDS]
    assert verify_export(input_dir, id_map, records) == []
    assert not (tmp_path / "unused").exists()
    # Idempotent for the same records; refuses anything else.
    assert adapter.export_upstream(input_dir) == 50
    with pytest.raises(SelectionError, match="different content"):
        AgentIFAdapter(tmp_path / "u", source=eval_json, split="sanity").export_upstream(input_dir)
    with pytest.raises(SelectionError, match="outside the input directory"):
        adapter.export_upstream(tmp_path / "x", tmp_path / "x" / "ids.json")
    (input_dir / "extra.txt").write_text("x")
    with pytest.raises(SelectionError, match="only eval.json"):
        adapter.export_upstream(input_dir)
    # Tampering is caught by the check.
    (input_dir / "extra.txt").unlink()
    exported[3]["constraints"][0]["desc"] += " (edited)"
    (input_dir / "eval.json").write_text(json.dumps(exported, ensure_ascii=False, indent=4), encoding="utf-8")
    problems = verify_export(input_dir, id_map, records)
    assert "eval.json changed after export" in problems
    assert any("is not pinned row" in p for p in problems)


def test_export_never_writes_into_the_pinned_data_dir(tmp_path, eval_json):
    data_dir = eval_json.parent
    before = sha256_file(eval_json)
    with pytest.raises(SelectionError):
        AgentIFAdapter(tmp_path / "unused", source=eval_json, split="parity").export_upstream(data_dir)
    assert sha256_file(eval_json) == before
