"""Offline tests for task generation, using a tiny fake upstream checkout."""

import json
import os
import stat
from pathlib import Path

import pytest
import yaml

from wildagteval import adapter as A


def _write_conv(path: Path, turns):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(json.dumps(t) for t in turns) + "\n")


@pytest.fixture
def fake_upstream(tmp_path, monkeypatch):
    root = tmp_path / "WildAGTEval"
    api = root / A.API_DIR
    cfg = api / "uncertainty_configs"
    cfg.mkdir(parents=True)
    for setting, (_, _, tf_file, _) in A.SETTINGS.items():
        fns = {"adhoc": ["play"], "unclear": ["power_on", "get_user_inventory"], "info_notice": ["play"], "irrelevant": ["search_recipes"]}[setting]
        (cfg / tf_file).write_text(yaml.safe_dump({"target_functions": fns}))
    (api / "extracted_api").mkdir(parents=True)
    (api / "extracted_api" / "centralized_prompt.md").write_text("clear docs\n")
    (api / "extracted_api" / "centralized_prompt_unclear.md").write_text("unclear docs\n")
    conv_a = [
        {"query": "q0", "api_sequence": [{"api": "get_user_inventory", "params": {}}, {"api": "power_on", "params": {"endpoints": ["1"]}}]},
        {"query": "q1", "api_sequence": [{"api": "get_user_inventory", "params": {}}, {"api": "play", "params": {"media_id": "m1"}}]},
    ]
    conv_b = [{"query": "r0", "api_sequence": [{"api": "search_recipes", "params": {"cuisine": "Thai"}}]}]
    _write_conv(root / A.DATA_DIR / "Conv_user1_A.jsonl", conv_a)
    _write_conv(root / A.DATA_DIR / "Conv_user2_B.jsonl", conv_b)
    _write_conv(root / A.PAPER50_DIR / "Conv_user1_A.jsonl", conv_a)
    excluded = tmp_path / "excluded.json"
    excluded.write_text(json.dumps({"excluded": []}))
    monkeypatch.setattr(A, "EXCLUDED_FILE", excluded)
    return root


def test_find_target_points_rules():
    turns = [{"api_sequence": [{"api": "get_user_inventory"}] + [{"api": "power_on"}] * 3},
             {"api_sequence": [{"api": "get_user_inventory"}] + [{"api": "power_on"}] * 3}]
    fns = ["get_user_inventory", "power_on"]
    # get_user_inventory is kept once per conversation in every config
    assert A.find_target_points(turns, fns, unclear_limits=False) == [(0, 0, "get_user_inventory")] + [(0, i, "power_on") for i in (1, 2, 3)] + [(1, i, "power_on") for i in (1, 2, 3)]
    # unclear config: at most 4 per function
    assert [p for p in A.find_target_points(turns, fns, unclear_limits=True) if p[2] == "power_on"] == [(0, 1, "power_on"), (0, 2, "power_on"), (0, 3, "power_on"), (1, 1, "power_on")]


def test_task_ids_are_sanitized_and_unique(fake_upstream):
    pts = A.list_test_points(fake_upstream)
    ids = [p.task_id for p in pts]
    assert len(ids) == len(set(ids))
    for i in ids:
        assert i.startswith("wildagteval__") and i == i.lower() and " " not in i and "_" not in i.split("__", 1)[1]
    assert "wildagteval__info-notice-conv-user1-a-turn1-step1-play" in ids


def test_generate_full(fake_upstream, tmp_path):
    out = tmp_path / "out"
    ad = A.WildAGTEvalAdapter(out, upstream_dir=fake_upstream)
    ad.run()
    tasks = sorted(p.name for p in out.iterdir())
    assert len(tasks) == len(A.list_test_points(fake_upstream)) == 5
    t = out / "wildagteval__unclear-conv-user1-a-turn0-step1-power-on"
    toml = (t / "task.toml").read_text()
    assert 'name = "wildagteval/wildagteval__unclear-conv-user1-a-turn0-step1-power-on"' in toml
    assert 'schema_version = "1.0"' in toml and "[task]" in toml and "authors" in toml
    compose = (t / "environment" / "docker-compose.yaml").read_text()
    assert "WILDAGT_SETTING=unclear" in compose and "WILDAGT_CONVERSATION=Conv_user1_A" in compose and "WILDAGT_TARGET=Turn0_Step1_power_on" in compose
    dockerfile = (t / "environment" / "Dockerfile").read_text()
    assert "centralized_prompt_unclear.md" in dockerfile and A.UPSTREAM_COMMIT in dockerfile
    import hashlib
    assert hashlib.sha256(b"unclear docs\n").hexdigest() in dockerfile
    assert A.UPSTREAM_COMMIT in (t / "environment" / "runtime" / "Dockerfile").read_text()
    gold = json.loads((t / "solution" / "gold.json").read_text())
    assert gold["main"][1]["api"] == "power_on" and gold["next_turn"][1]["api"] == "play"
    assert json.loads((t / "tests" / "expected.json").read_text()) == {"setting": "unclear", "conversation": "Conv_user1_A", "target": "Turn0_Step1_power_on"}
    # no unrendered placeholders, executables set
    for f in t.rglob("*"):
        if f.is_file() and f.suffix in (".toml", ".yaml", "") and f.name != "wildagt":
            assert not any("{" + k + "}" in f.read_text() for k in ("task_name", "setting", "conversation", "target", "upstream_commit", "prompt_file", "prompt_sha256"))
    for rel in ("solution/solve.sh", "tests/test.sh", "environment/wildagt"):
        assert os.stat(t / rel).st_mode & stat.S_IXUSR
    # gold answers never go into the agent's container build context
    assert not any("api_sequence" in f.read_text(errors="ignore") or "gold" in f.name for f in (t / "environment").rglob("*") if f.is_file() and f.name != "server.py")


def test_last_turn_has_no_next_turn(fake_upstream, tmp_path):
    out = tmp_path / "out"
    A.WildAGTEvalAdapter(out, upstream_dir=fake_upstream, task_ids=["irrelevant-conv-user2-b-turn0-step0-search-recipes"]).run()
    gold = json.loads((out / "wildagteval__irrelevant-conv-user2-b-turn0-step0-search-recipes" / "solution" / "gold.json").read_text())
    assert gold["next_turn"] is None


def test_limit_overwrite_and_unknown_ids(fake_upstream, tmp_path):
    out = tmp_path / "out"
    A.WildAGTEvalAdapter(out, upstream_dir=fake_upstream, limit=2).run()
    assert len(list(out.iterdir())) == 2
    marker = next(out.iterdir()) / "task.toml"
    marker.write_text("edited")
    A.WildAGTEvalAdapter(out, upstream_dir=fake_upstream, limit=2).run()
    assert marker.read_text() == "edited"  # kept without --overwrite
    A.WildAGTEvalAdapter(out, upstream_dir=fake_upstream, limit=2, overwrite=True).run()
    assert marker.read_text() != "edited"
    with pytest.raises(SystemExit):
        A.WildAGTEvalAdapter(out, upstream_dir=fake_upstream, task_ids=["nope"]).run()


def test_exclusions_applied_and_checked(fake_upstream, tmp_path, monkeypatch):
    ex = tmp_path / "ex.json"
    ex.write_text(json.dumps({"excluded": [{"setting": "adhoc", "conversation": "Conv_user1_A", "target": "Turn1_Step1_play"}]}))
    monkeypatch.setattr(A, "EXCLUDED_FILE", ex)
    ids = {p.task_id for p in A.WildAGTEvalAdapter(tmp_path / "o", upstream_dir=fake_upstream).selected_points()}
    assert "wildagteval__adhoc-conv-user1-a-turn1-step1-play" not in ids and len(ids) == 4
    ex.write_text(json.dumps({"excluded": [{"setting": "adhoc", "conversation": "Conv_user1_A", "target": "Turn9_Step9_play"}]}))
    with pytest.raises(SystemExit):  # an exclusion that is not an upstream target point is an error
        A.WildAGTEvalAdapter(tmp_path / "o", upstream_dir=fake_upstream).selected_points()


def test_parity_split_comes_from_paper50_and_is_stable(fake_upstream, tmp_path, monkeypatch):
    monkeypatch.setattr(A, "PARITY_FRACTION", 0.5)
    a = A.WildAGTEvalAdapter(tmp_path / "o", upstream_dir=fake_upstream, split="parity").selected_points()
    b = A.WildAGTEvalAdapter(tmp_path / "o", upstream_dir=fake_upstream, split="parity").selected_points()
    assert a == b and len(a) == 2
    assert all(p.conversation == "Conv_user1_A" for p in a)


def test_parity_split_refuses_a_directory_with_other_tasks(fake_upstream, tmp_path, monkeypatch):
    monkeypatch.setattr(A, "PARITY_FRACTION", 0.5)
    out = tmp_path / "out"
    A.WildAGTEvalAdapter(out, upstream_dir=fake_upstream).run()  # full split: 5 tasks
    with pytest.raises(SystemExit, match="outside the parity split"):
        A.WildAGTEvalAdapter(out, upstream_dir=fake_upstream, split="parity").run()
    par = tmp_path / "parity"
    A.WildAGTEvalAdapter(par, upstream_dir=fake_upstream, split="parity").run()
    A.WildAGTEvalAdapter(par, upstream_dir=fake_upstream, split="parity").run()  # re-running in place is fine
    assert len(list(par.iterdir())) == 2


def test_parity_split_has_its_own_default_directory():
    from wildagteval import main as M
    assert M.DEFAULT_PARITY_OUTPUT_DIR != M.DEFAULT_OUTPUT_DIR
    assert M.DEFAULT_PARITY_OUTPUT_DIR.parent == M.DEFAULT_OUTPUT_DIR.parent


def test_real_exclusion_file_is_well_formed():
    data = json.loads(Path(A.__file__).with_name("excluded_test_points.json").read_text())
    assert data["upstream_commit"] == A.UPSTREAM_COMMIT
    ex = data["excluded"]
    assert len(ex) == 63 and len({(e["setting"], e["conversation"], e["target"]) for e in ex}) == 63
    assert {e["setting"] for e in ex} <= set(A.SETTINGS)
