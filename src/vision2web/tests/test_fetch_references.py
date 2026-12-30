"""Offline tests of pinned public candidate downloads. No submissions are executed."""

import hashlib
import importlib.util
import io
import json
from collections import Counter
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "fetch_references", Path(__file__).parents[1] / "tools/fetch_references.py"
)
fetcher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(fetcher)


def file(name):
    return {"path": f"submission/webpage/demo/{name}", "type": "file"}


def select(rows):
    return fetcher.select_files("submission/webpage", rows, ["demo"])["demo"]


def test_select_staged_sources_only():
    rows = [
        file(n)
        for n in (
            "start.sh",
            "src/index.js",
            "results/trial.json",
            "workflow.json",
            ".playwright-cli/log",
            "test_results/reward.txt",
            ".env.local",
            ".npmrc",
            ".server.pid",
        )
    ]
    assert set(select(rows)) == {"start.sh", "src/index.js"}
    with pytest.raises(ValueError, match="startup"):
        select(rows[1:])
    with pytest.raises(ValueError, match="Duplicate"):
        select([rows[0], rows[0]])
    for invalid in (
        file("../other"),
        file("logs/../../start.sh"),
        file("src//x"),
        {"path": "wrong/webpage/demo/start.sh", "type": "file"},
    ):
        with pytest.raises(ValueError):
            select(rows + [invalid])


def test_follow_pinned_tree_pages(monkeypatch):
    items = iter([file("start.sh"), file("src/app")])
    links = iter([f'<{fetcher.TREE}next>; rel="next"', None])

    def get(*args, **kwargs):
        resp = io.BytesIO(json.dumps([next(items)]).encode())
        resp.headers = {"Link": next(links)}
        return resp

    monkeypatch.setattr(fetcher.urllib.request, "urlopen", get)
    assert list(fetcher.list_files("submission/webpage")) == [file("start.sh"), file("src/app")]


def test_replacement_is_a_whole_submission_without_mixing_files(monkeypatch):
    monkeypatch.setattr(fetcher, "SUBMISSIONS", {"webpage": "primary", "website": "other"})
    monkeypatch.setattr(fetcher, "REPLACEMENTS", {"webpage/b": "replacement"})
    seen = []

    def tree(prefix):
        seen.append(prefix)
        paths = {
            "primary/webpage": ["a/start.sh", "b/start.sh", "b/unusable.html"],
            "replacement/webpage/b": ["start.sh", "index.html", "evaluation_result.json"],
        }
        return [{"type": "file", "path": f"{prefix}/{p}"} for p in paths[prefix]]

    monkeypatch.setattr(fetcher, "list_files", tree)
    tasks = ["webpage/b", "webpage/a"]
    chosen = list(fetcher.candidate_sources(tasks))
    assert [(tid, src, sorted(files)) for tid, src, files in chosen] == [
        ("webpage/b", "replacement", ["index.html", "start.sh"]),
        ("webpage/a", "primary", ["start.sh"]),
    ]
    assert seen == ["primary/webpage", "replacement/webpage/b"]
    assert chosen[0][2]["start.sh"]["path"] == "replacement/webpage/b/start.sh"


@pytest.mark.parametrize("lfs", [False, True])
def test_verify_cached_contents_and_detect_corruption(tmp_path, lfs, monkeypatch):
    data = b"test"
    sha = hashlib.sha256(data).hexdigest()
    oid = hashlib.sha1(b"blob 4\0test").hexdigest()
    item = {**file("start.sh"), "size": 4, "oid": oid}
    if lfs:
        item["lfs"] = {"oid": sha}
    cache = tmp_path / "cache"
    cache.mkdir()
    monkeypatch.setattr(fetcher.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(data))
    assert fetcher.materialize(item, tmp_path / "first", cache) == sha
    assert (tmp_path / "first").read_bytes() == data
    monkeypatch.setattr(
        fetcher.urllib.request, "urlopen", lambda *a, **k: pytest.fail("unexpected network")
    )
    assert fetcher.materialize(item, tmp_path / "second", cache) == sha
    (cache / (sha if lfs else oid)).write_bytes(b"oops")
    with pytest.raises(ValueError, match="differs"):
        fetcher.materialize(item, tmp_path / "third", cache)
    assert not (tmp_path / "third").exists()


def test_reference_selection_matches_the_audit():
    audit = json.loads((fetcher.DATA.parents[2] / "validation/all-193.json").read_text())
    tasks = [row["id"] for row in json.loads((fetcher.DATA / "catalog.json").read_text())["tasks"]]
    subset = json.loads((fetcher.DATA / "parity_subset.json").read_text())
    assert len(tasks) == len(set(tasks)) == audit["generated_tasks"] == 193
    assert audit["candidate_revision"] == fetcher.REVISION
    assert fetcher.REPLACEMENTS.keys() <= set(tasks)
    assert fetcher.REPLACEMENTS.keys().isdisjoint(subset["reference_calibration_ids"])
    sources = {}
    for key in tasks:
        level = key.split("/")[0]
        sources[key] = fetcher.REPLACEMENTS.get(key, fetcher.SUBMISSIONS[level])
        if key in fetcher.REPLACEMENTS:
            assert sources[key] != fetcher.SUBMISSIONS[level]
    counts = Counter((key.split("/")[0], label) for key, label in sources.items())
    assert counts == {(r["level"], r["submission"]): r["tasks"] for r in audit["candidate_sources"]}
    checks = audit["startup_checks"]
    mapping = json.dumps(sources, sort_keys=True, separators=(",", ":")).encode()
    assert hashlib.sha256(mapping).hexdigest() == checks["submission_map_sha256"]
    assert checks["replacements_by_level"] == Counter(k.split("/")[0] for k in fetcher.REPLACEMENTS)
    assert checks["sites"] == len(tasks) == sum(checks["sites_by_level"].values())
    assert checks["png_files"] == sum(checks["pngs_by_level"].values())
    assert checks["no_initial_checkpoint"] == ["frontend/uk_ixl", "website/scenario"]
    assert checks["model_calls"] == 0 and checks["score"] is None
    assert checks["comparison_subset"]["sites"] == len(subset["tasks"])
    assert (
        checks["comparison_subset"]["task_manifest_sha256"]
        == hashlib.sha256((fetcher.DATA / "parity_subset.json").read_bytes()).hexdigest()
    )

    assert checks["sites_by_level"] == Counter(key.split("/")[0] for key in tasks)
    assert checks["pngs_by_level"] == {"webpage": 300, "frontend": 69, "website": 28}
    assert sum(checks["network"].values()) == checks["sites"]
    assert checks["comparison_subset"]["png_files"] == 19
    assert checks["constant_color_pngs"] == checks["pngs_shared_across_projects"] == 0
    # The original startup receipts predate the scoring-only change. Keep both
    # revisions identifiable and check that the capture code hasn't changed.
    workflow = audit["workflow_checks"]
    for key in ("startup_checks", "static_capture_checks", "replacement_capture_checks"):
        assert audit[key]["verifier_sha256"] == workflow["previous_verifier_sha256"]
    verifier = (fetcher.DATA.parent / "task-template/tests/verify.py").read_bytes()
    # The earlier prompt and capture receipts remain bound to the old revision.
    # The new audit regenerates the full export without claiming new judge runs.
    import ast

    scoring = audit["scoring_revision"]
    assert scoring["compared_to_startup_sha256"] == checks["verifier_sha256"]
    assert scoring["prior_workflow_verifier_sha256"] == workflow["current_verifier_sha256"]
    runtime = audit["deployment_revision"]
    assert runtime["prior_scoring_verifier_sha256"] == scoring["verifier_sha256"]
    verdict = audit["verdict_revision"]
    assert verdict["prior_deployment_verifier_sha256"] == runtime["verifier_sha256"]
    assert hashlib.sha256(verifier).hexdigest() == verdict["verifier_sha256"]
    metrics = (fetcher.DATA.parent / "metrics.py").read_bytes()
    assert hashlib.sha256(metrics).hexdigest() == verdict["metrics_sha256"]
    assert verdict["generated_and_parsed"] == len(tasks)
    assert verdict["files_checked"] == runtime["files_checked"]
    assert verdict["changed_bytes_per_task"] == ["tests/metrics.py", "tests/verify.py"]
    assert verdict["model_calls"] == 0 and verdict["score"] is None
    assert runtime["generated_and_parsed"] == len(tasks)
    assert runtime["files_checked"] == scoring["files_checked"]
    assert runtime["model_calls"] == 0 and runtime["score"] is None
    assert runtime["changed_functions_since_scoring_audit"] == ["deploy"]
    control = runtime["startup_control"]
    assert control["harbor_initial_captures"] == 3
    assert control["fixed_uid_1000"] == control["upstream_root"] == "served exact index"
    assert scoring["generated_and_parsed"] == len(tasks)
    assert scoring["files_checked"] == workflow["files_compared"]
    assert scoring["model_calls"] == 0 and scoring["score"] is None
    assert scoring["changed_bytes_per_task"] == ["tests/verify.py"]
    allowed = {
        "capture_static",
        "evaluate",
        "validate_functional_evidence",
        "validate_visual_evidence",
    }
    assert set(scoring["changed_functions_since_workflow_audit"]) == allowed
    assert verdict["changed_verifier_functions"] == ["evaluate", "validate_functional_evidence"]
    other = "\n".join(
        ast.dump(node)
        for node in ast.parse(verifier).body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and node.name not in verdict["changed_verifier_functions"]
    )
    assert hashlib.sha256(other.encode()).hexdigest() == verdict["unchanged_definitions_sha256"]
    assert workflow["generated_tasks"] == len(tasks)
    assert workflow["model_calls"] == 0 and workflow["score"] is None
    assert (
        workflow["gui_prompts_matched"] + workflow["static_commands"]
        == audit["inventory"]["workflows"]
    )
    assert workflow["static_commands_matched"] + 1 == workflow["static_commands"]
    exceptions = {workflow[k]["id"] for k in ("quoted_path", "capture_without_design")}
    assert exceptions == set(workflow["capture_only_sha256"])
    assert exceptions.isdisjoint(row["id"] for row in subset["tasks"])


@pytest.mark.parametrize("split", ["pilot", "parity", "historical-10"])
def test_candidate_selection_uses_the_measured_split(monkeypatch, tmp_path, split):
    plan = json.loads((fetcher.DATA / "parity_subset.json").read_text())
    expected = plan["pilot_ids"] if split == "pilot" else [t["id"] for t in plan["tasks"]]

    class Selected(Exception):
        pass

    def inspect_selection(ids):
        assert ids == expected
        raise Selected

    monkeypatch.setattr(fetcher, "candidate_sources", inspect_selection)
    with pytest.raises(Selected):
        fetcher.fetch(split, tmp_path / "candidates", tmp_path / "cache")
