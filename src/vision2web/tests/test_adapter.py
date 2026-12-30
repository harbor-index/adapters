"""Structural and scoring controls; real-input generation is an explicit integration test."""

import asyncio
import importlib.util
import io
import json
import os
import subprocess
import sys
import tarfile
import tomllib
from pathlib import Path

import pytest

from vision2web.adapter import Vision2WebAdapter, load_prompts, reference_inventory, slug
from vision2web.metrics import aggregate, task_reward
from vision2web.pins import DATASET_REVISION
from vision2web.sources import PACKAGE_DIR, catalog, check_upstream, extract_archive, sha256


def adapter(tmp_path, **kwargs):
    return Vision2WebAdapter(
        output_dir=tmp_path / "out",
        dataset_dir=tmp_path / "data",
        upstream_dir=tmp_path / "upstream",
        **kwargs,
    )


def test_full_catalog_and_names(tmp_path):
    rows = adapter(tmp_path).selected()
    assert len(rows) == 193
    assert {
        level: sum(r["level"] == level for r in rows)
        for level in ["webpage", "frontend", "website"]
    } == {"webpage": 100, "frontend": 66, "website": 27}
    assert sum(len(r["prototypes"]) for r in rows) == 918
    assert sum(r["num_test_cases"] for r in rows) == 1255
    assert len({slug(row) for row in rows}) == 193


def test_unknown_id_does_not_silently_generate(tmp_path):
    with pytest.raises(ValueError, match="Unknown task"):
        adapter(tmp_path, task_ids=["website/does-not-exist"]).selected()
    assert not (tmp_path / "out").exists()


def test_selection_aliases(tmp_path):
    row = next(r for r in catalog() if r["id"] == "website/filmmovement")
    assert adapter(tmp_path, task_ids=["zai-org/" + slug(row)]).selected() == [row]
    assert len(adapter(tmp_path, split="references").selected()) == 3
    with pytest.raises(ValueError):
        adapter(tmp_path, limit=0).selected()


def test_reference_inventory_checks_all_requested_sites(tmp_path):
    task = "webpage/example"
    site = tmp_path / task
    site.mkdir(parents=True)
    start = site / "start.sh"
    start.write_text("echo example")
    (site / ".DS_Store").touch()
    expected = {task: {"start.sh": sha256(start)}}
    assert reference_inventory(tmp_path, [task]) == expected
    with pytest.raises(ValueError, match="start.sh for frontend/missing"):
        reference_inventory(tmp_path, [task, "frontend/missing"])
    (site / "copy").symlink_to(start)
    with pytest.raises(ValueError, match="symlink"):
        reference_inventory(tmp_path, [task])


@pytest.mark.parametrize("change", ["extra", "modified", "duplicate", "missing", "revision"])
def test_reference_receipt_mismatch_is_fatal(tmp_path, change):
    task = "webpage/example"
    site = tmp_path / task
    site.mkdir(parents=True)
    start = site / "start.sh"
    start.write_text("echo example")
    receipt = tmp_path / "candidate-sources.json"
    row = {
        "task": task,
        "dataset_revision": DATASET_REVISION,
        "candidate_files": [{"path": "start.sh", "sha256": sha256(start)}],
    }
    receipt.write_text(json.dumps([row]))
    assert reference_inventory(tmp_path, [task]) == {task: {"start.sh": sha256(start)}}
    if change == "extra":
        (site / "untracked").touch()
    elif change == "modified":
        start.write_text("echo changed")
    elif change == "duplicate":
        row["candidate_files"] *= 2
    elif change == "revision":
        row["dataset_revision"] = "another-version"
    receipt.write_text(json.dumps([] if change == "missing" else [row]))
    with pytest.raises(ValueError, match="reference|receipt"):
        reference_inventory(tmp_path, [task])


def test_archive_traversal_is_rejected(tmp_path):
    archive = tmp_path / "bad.tar.gz"
    with tarfile.open(archive, "w:gz") as stream:
        item = tarfile.TarInfo("webpage/../../escape")
        item.size = 1
        stream.addfile(item, io.BytesIO(b"x"))
    with pytest.raises(ValueError, match="Unsafe"):
        extract_archive(archive, tmp_path / "out", "webpage")
    assert not (tmp_path / "escape").exists()


def record(id, level, prototypes, functions=()):
    return {
        "id": id,
        "level": level,
        "prototypes": {str(i): v for i, v in enumerate(prototypes)},
        "function": {str(i): v for i, v in enumerate(functions)},
    }


def test_official_pooling_is_not_mean_of_task_rewards():
    rows = [
        record("a", "webpage", [0]),
        record("b", "webpage", [1] * 9),
        record("c", "frontend", [1], [0]),
        record("d", "frontend", [1], [1] * 9),
        record("e", "website", [1], [1]),
    ]
    value = aggregate(rows)
    assert value["levels"]["webpage"]["score"] == pytest.approx(0.9)
    assert value["levels"]["frontend"]["score"] == pytest.approx(0.95)
    assert value["overall"] == pytest.approx(0.95)
    assert sum(task_reward(r) for r in rows) / len(rows) != pytest.approx(0.95)


def test_missing_levels_are_not_a_full_benchmark_score():
    assert aggregate([record("a", "webpage", [0.5])])["overall"] is None


def test_invalid_or_duplicate_scores_are_rejected():
    with pytest.raises(ValueError):
        task_reward(record("a", "webpage", [float("nan")]))
    with pytest.raises(ValueError):
        aggregate([record("a", "webpage", [1]), record("a", "webpage", [1])])


@pytest.fixture
def verifier(monkeypatch):
    # Load the generated verifier's key gate without importing model clients.
    import sys

    from vision2web import metrics

    monkeypatch.setitem(sys.modules, "metrics", metrics)
    spec = importlib.util.spec_from_file_location(
        "v2w_verify", PACKAGE_DIR / "task-template/tests/verify.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    for name in list(os.environ):
        if name.startswith("VISION2WEB_"):
            monkeypatch.delenv(name)
    return module


def test_model_calls_are_opt_in(verifier):
    with pytest.raises(RuntimeError, match="disabled"):
        verifier.settings({"level": "website"})


def test_l1_needs_only_visual_credentials(verifier, monkeypatch):
    for name, value in {
        "ENABLE_MODEL_GRADING": "1",
        "VISUAL_API_KEY": "test-only",
        "VISUAL_BASE_URL": "https://example.invalid/v1",
    }.items():
        monkeypatch.setenv("VISION2WEB_" + name, value)
    assert verifier.settings({"level": "webpage"})["FUNCTIONAL_API_KEY"] == ""
    with pytest.raises(RuntimeError, match="functional judge"):
        verifier.settings({"level": "frontend"})


def test_disabled_grading_removes_stale_reward(verifier, monkeypatch, tmp_path):
    root, logs = tmp_path / "tests", tmp_path / "logs"
    data = root / "data/webpage/example"
    data.mkdir(parents=True)
    logs.mkdir()
    (root / "task.json").write_text(json.dumps({"level": "webpage", "task_name": "example"}))
    (data / "workflow.json").write_text("[]")
    (logs / "reward.txt").write_text("1")
    monkeypatch.setattr(verifier, "ROOT", root)
    monkeypatch.setattr(verifier, "LOGS", logs)
    with pytest.raises(RuntimeError, match="disabled"):
        asyncio.run(verifier.main())
    assert not (logs / "reward.txt").exists()


@pytest.fixture
def real_sources():
    upstream, dataset = (
        os.environ.get("VISION2WEB_TEST_UPSTREAM"),
        os.environ.get("VISION2WEB_TEST_DATA"),
    )
    if not upstream or not dataset:
        pytest.skip(
            "Set VISION2WEB_TEST_UPSTREAM and VISION2WEB_TEST_DATA for real-input integration"
        )
    return Path(upstream), Path(dataset)


def test_workflow_captures_cover_the_pinned_design_inventory(real_sources):
    _, dataset = real_sources
    unscored = []
    static = gui = validated = 0
    for row in catalog():
        project = dataset / row["id"]
        designs = {path.name for path in (project / "prototypes").glob("*.jpg")}
        assert designs == set(row["prototypes"])
        workflows = json.loads((project / "workflow.json").read_bytes())
        captures = []
        for index, step in enumerate(workflows):
            cases = step.get("content", [])
            validated += sum(bool(case.get("validations")) for case in cases)
            if not cases and step.get("prototype"):
                static += 1
            else:
                gui += 1
            for name in step.get("prototype", {}):
                filename = name + ".jpg"
                if filename in designs:
                    captures.append(filename)
                else:
                    # The pinned Company action has neither a design nor a scored GUI case.
                    assert cases and not any(case.get("validations") for case in cases)
                    unscored.append((row["id"], index, filename))
        assert sorted(captures) == sorted(designs)
    assert (static, gui, validated) == (304, 615, 1255)
    assert unscored == [("frontend/1daycloud", 6, "company.jpg")]


@pytest.fixture
def pinned_verifier(tmp_path, real_sources, verifier, monkeypatch):
    upstream, dataset = real_sources
    source = "vision2web/analyze/analyzer.py"
    assert source in check_upstream(upstream)
    spec = importlib.util.spec_from_file_location("vision2web.analyze.analyzer", upstream / source)
    analyzer = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(analyzer)
    monkeypatch.setitem(sys.modules, spec.name, analyzer)
    monkeypatch.setattr(sys, "path", sys.path.copy())
    monkeypatch.setattr(verifier, "ROOT", tmp_path)
    (tmp_path / "data").symlink_to(dataset.resolve(), target_is_directory=True)
    return verifier


@pytest.mark.parametrize(
    "case,verdict,diagnostic,passed",
    [
        (1, '{"result":"Fail"}', None, 23),
        (1, '{"result":"Pass","reasoning":"open "menu""}', "unreadable_verdicts", 23),
        (1, '{"result":"Passed"}', "nonstandard_verdicts", 24),
        (0, "?", "unreadable_verdicts", 24),
    ],
)
def test_scenario_verdict_only_affects_its_scored_case(
    tmp_path, pinned_verifier, monkeypatch, case, verdict, diagnostic, passed
):
    task = next(row for row in catalog() if row["id"] == "website/scenario")
    workflows = json.loads((tmp_path / "data/website/scenario/workflow.json").read_bytes())
    monkeypatch.setattr(pinned_verifier, "RESULTS", tmp_path)
    root = tmp_path / "test_results"
    for i, workflow in enumerate(workflows):
        for j, _ in enumerate(workflow["content"]):
            path = root / f"workflow_{i}/test_case_{j}/result.json"
            path.parent.mkdir(parents=True)
            path.write_text(verdict if (i, j) == (1, case) else '{"result":"Pass"}')
    (root / "prototypes").mkdir()
    for filename in task["prototypes"]:
        (root / "prototypes" / f"{Path(filename).stem}_scores.json").write_text('[{"score":0.5}]')

    events = pinned_verifier.verdict_events(root, 1, workflows[1])
    assert {k: v for k, v in events.items() if v} == ({diagnostic: [case]} if diagnostic else {})
    record = pinned_verifier.read_original_scores(task, True)
    assert len(record["function"]) == 24
    assert sum(record["function"].values()) == passed
    assert task_reward(record) == pytest.approx((0.5 + passed / 24) / 2)


def test_pinned_analyzer_keeps_unreached_items_in_every_denominator(
    tmp_path, real_sources, pinned_verifier, monkeypatch
):
    """Synthetic judge files exercise scoring, without building or grading a site."""
    _, dataset = real_sources
    verifier = pinned_verifier
    for task in catalog():
        results = tmp_path / task["id"]
        monkeypatch.setattr(verifier, "RESULTS", results)
        prototypes = results / "test_results/prototypes"
        prototypes.mkdir(parents=True)
        first = Path(task["prototypes"][0]).stem
        (prototypes / f"{first}_scores.json").write_text('[{"score": 0.2}]')
        workflows = json.loads((dataset / task["id"] / "workflow.json").read_bytes())
        keys = [
            f"workflow_{i}:test_case_{j}"
            for i, wf in enumerate(workflows)
            for j, case in enumerate(wf.get("content", []))
            if case.get("validations")
        ]
        assert len(keys) == task["num_test_cases"]
        if keys:
            case_dir = results / "test_results" / keys[0].replace(":", "/")
            case_dir.mkdir(parents=True)
            (case_dir / "result.json").write_text('{"result":"Pass"}')

        record = verifier.read_original_scores(task, True)
        assert record["prototypes"] == {
            Path(filename).stem: 0.2 if Path(filename).stem == first else 0.0
            for filename in task["prototypes"]
        }
        assert record["function"] == {key: int(key == keys[0]) for key in keys}
        expected = 0.2 / len(task["prototypes"])
        if task["level"] != "webpage":
            expected = (expected + (1 / len(keys) if keys else 0)) / 2
        assert task_reward(record) == pytest.approx(expected)
        failed = verifier.read_original_scores(task, False)
        assert task_reward(failed) == 0
        for kind in ("prototypes", "function"):
            assert failed[kind].keys() == record[kind].keys()


def test_real_task_generation_hides_workflows_and_preserves_prompts(tmp_path, real_sources):
    upstream, dataset = real_sources
    obj = Vision2WebAdapter(tmp_path / "out", dataset, upstream, split="references", memory_mb=2048)
    paths = obj.run()
    assert len(paths) == 3
    prompts = load_prompts(upstream)
    for path in paths:
        cfg = tomllib.loads((path / "task.toml").read_text())
        level = cfg["metadata"]["level"]
        assert (path / "instruction.md").read_text() == prompts[level]
        assert not (path / "environment/input/workflow.json").exists()
        assert list((path / "tests/data").glob("*/*/workflow.json"))
        assert cfg["environment"]["memory_mb"] == 2048
        assert cfg["agent"]["timeout_sec"] == cfg["verifier"]["timeout_sec"] == 36000
        assert cfg["verifier"]["environment_mode"] == "separate"
        assert cfg["task"]["authors"]
        assert (
            json.loads((path / "provenance.json").read_text())["reference_status"] == "not supplied"
        )
    before = {
        str(p.relative_to(tmp_path / "out")): p.read_bytes()
        for p in (tmp_path / "out").rglob("*")
        if p.is_file()
    }
    with pytest.raises(FileExistsError):
        obj.run()
    obj.overwrite = True
    obj.run()
    after = {
        str(p.relative_to(tmp_path / "out")): p.read_bytes()
        for p in (tmp_path / "out").rglob("*")
        if p.is_file()
    }
    assert before == after


def test_changed_upstream_source_is_detected(tmp_path):
    with pytest.raises(ValueError, match="differs"):
        check_upstream(tmp_path)


def test_frozen_comparison_splits(tmp_path):
    pilot = adapter(tmp_path, split="pilot").selected()
    parity = adapter(tmp_path, split="parity").selected()
    assert adapter(tmp_path, split="historical-10").selected() == parity
    assert [
        sum(t["level"] == level for t in pilot) for level in ["webpage", "frontend", "website"]
    ] == [2, 2, 1]
    assert [
        sum(t["level"] == level for t in parity) for level in ["webpage", "frontend", "website"]
    ] == [5, 4, 1]
    assert all(t in parity for t in pilot)
    assert [t["id"] for t in parity if t not in pilot] == [
        "webpage/makeshift",
        "webpage/usgs",
        "webpage/backupassist",
        "frontend/forum_vectorworks",
        "frontend/caplugs",
    ]
    assert sum(len(t["prototypes"]) for t in parity) == 47
    assert sum(t["num_test_cases"] for t in parity) == 56
    with pytest.raises(ValueError, match="Unknown split"):
        adapter(tmp_path, split="typo").selected()


def test_rebuild_parity_manifest_offline():
    script = Path(__file__).parents[1] / "tools/select_parity.py"
    rebuilt = subprocess.check_output([sys.executable, script])
    assert rebuilt == (PACKAGE_DIR / "data/parity_subset.json").read_bytes()


def test_asset_content_changes_rejected_before_writing(tmp_path, real_sources):
    import shutil

    upstream, dataset = real_sources
    task_id = "webpage/recipecloud"
    project = tmp_path / "data" / task_id
    shutil.copytree(dataset / task_id, project)
    next((project / "prototypes").glob("*.jpg")).write_bytes(b"changed")
    obj = Vision2WebAdapter(tmp_path / "out", tmp_path / "data", upstream, task_ids=[task_id])
    with pytest.raises(ValueError, match="Input files differ"):
        obj.run()
    assert not obj.output_dir.exists()


def test_unpinned_extra_code_not_copied(tmp_path, real_sources):
    import shutil

    upstream, dataset = real_sources
    for rel in check_upstream(upstream):
        dest = tmp_path / "checkout" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(upstream / rel, dest)
    extra = tmp_path / "checkout/vision2web/extra.py"
    extra.write_text("unrelated = True")
    obj = Vision2WebAdapter(
        tmp_path / "out", dataset, tmp_path / "checkout", task_ids=["webpage/recipecloud"]
    )
    [output] = obj.run()
    assert not (output / "tests/upstream/vision2web/extra.py").exists()


@pytest.mark.parametrize("field", ["timeout_sec", "memory_mb"])
@pytest.mark.parametrize("value", [0, -1, 1.5, True])
def test_reject_invalid_phase_limits(tmp_path, field, value):
    with pytest.raises(ValueError, match=field):
        adapter(tmp_path, **{field: value})


@pytest.mark.parametrize("flag", ["--timeout", "--memory-mb"])
def test_invalid_limits_rejected_before_download(flag, monkeypatch, capsys):
    from vision2web import main

    monkeypatch.setattr(main, "fetch_upstream", lambda _: pytest.fail("Unexpected download"))
    monkeypatch.setattr("sys.argv", ["vision2web", "--download", flag, "0"])
    with pytest.raises(SystemExit) as error:
        main.main()
    assert error.value.code == 2
    assert f"{flag} must be positive" in capsys.readouterr().err


def test_parity_cli_applies_both_resource_limits(tmp_path, real_sources, monkeypatch):
    from vision2web.main import main

    upstream, dataset = real_sources
    out = tmp_path / "parity"
    monkeypatch.setattr(
        "sys.argv",
        [
            "vision2web",
            "--split",
            "parity",
            "--task-ids",
            "frontend/forum_vectorworks",
            "--upstream-dir",
            str(upstream),
            "--dataset-dir",
            str(dataset),
            "--output-dir",
            str(out),
            "--memory-mb",
            "3072",
            "--timeout",
            "86400",
        ],
    )
    main()
    task = out / "vision2web-frontend-forum-vectorworks"
    spec = tomllib.loads((task / "task.toml").read_text())
    assert spec["agent"]["timeout_sec"] == spec["verifier"]["timeout_sec"] == 86400
    for env in [spec["environment"], spec["verifier"]["environment"]]:
        assert env["memory_mb"] == 3072
        assert env["build_timeout_sec"] == 1800
    assert json.loads((task / "tests/task.json").read_text())["id"] == "frontend/forum_vectorworks"
