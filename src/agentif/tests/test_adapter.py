"""Task generation: coverage, naming, determinism, file contract and hidden grading data."""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from pathlib import Path

from harbor.models.task.config import TaskConfig

from agentif.adapter import EXPECTED_TASKS, AgentIFAdapter, render_conversation, task_id_for

REQUIRED = ["task.toml", "instruction.md", "environment/Dockerfile", "solution/solve.sh", "tests/test.sh"]


def tree_digest(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in root.rglob("*") if p.is_file()):
        digest.update(str(path.relative_to(root)).encode())
        digest.update(path.read_bytes())
        digest.update(str(path.stat().st_mode & 0o777).encode())
    return digest.hexdigest()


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
        assert config.artifacts == ["/workspace/response.txt"]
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


PARITY_IDS = [
    "agentif-009",
    "agentif-014",
    "agentif-022",
    "agentif-046",
    "agentif-128",
    "agentif-138",
    "agentif-158",
    "agentif-242",
    "agentif-250",
    "agentif-256",
    "agentif-283",
    "agentif-285",
    "agentif-355",
    "agentif-465",
    "agentif-476",
    "agentif-524",
    "agentif-642",
    "agentif-664",
    "agentif-695",
    "agentif-702",
]


def test_parity_split_is_fixed_and_stratified(tmp_path, eval_json, records):
    from agentif.adapter import parity_subset, task_features

    subset = parity_subset(records)
    assert [task_id_for(i) for i in subset] == PARITY_IDS
    feats = [task_features(records[i]) for i in subset]
    assert sum(f["language"] == "zh" for f in feats) == 8
    assert sum(f["grading"] == "code" for f in feats) == 3
    assert sum(f["turns"] == "multi" for f in feats) == 5
    assert sum(f["condition_only"] for f in feats) >= 1
    written = AgentIFAdapter(tmp_path / "p", source=eval_json, split="parity").run()
    assert sorted(p.name for p in written) == PARITY_IDS


def test_export_matches_generated_subset(tmp_path, eval_json, records):
    out = tmp_path / "data" / "parity" / "eval.json"
    assert AgentIFAdapter(tmp_path / "unused", source=eval_json, split="parity").export_upstream(out) == 20
    exported = json.loads(out.read_text(encoding="utf-8"))
    assert exported == [records[int(t.split("-")[1])] for t in PARITY_IDS]
    assert not (tmp_path / "unused").exists()


def test_full_split_is_unchanged(tasks_dir):
    assert len(list(tasks_dir.iterdir())) == EXPECTED_TASKS
