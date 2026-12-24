"""Offline checks for parity setup. No Docker or model calls."""

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

BASE = Path(__file__).resolve().parents[1]


def load_helper(name):
    spec = importlib.util.spec_from_file_location(name, BASE / "parity" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prep = load_helper("prepare")
grade = load_helper("regrade")


def overlay():
    return {
        "agent": {
            "system_template": "system\n",
            "instance_template": "{{ env.RUN_CONDITION }}\n{{task}}\nsubmit",
        },
        "environment": {
            "cwd": "/testbed",
            "timeout": 60,
            "interpreter": ["bash", "-c"],
            "env": {"RUN_CONDITION": "none"},
        },
        "model": {
            "format_error_template": "error",
            "set_cache_control": "default_end",
            "observation_template": "tool {{output}}",
            "model_kwargs": {},
        },
    }


def test_harbor_instruction_roundtrip(tmp_path):
    src = overlay()
    cfg = prep.agent_config(src)
    text = "\n  literal {{task}} and quotes ' \"\r\nline two\n\n"
    instruction, sig = prep.messages(src, cfg, text)
    target = tmp_path / "instruction.md"
    target.write_text(instruction)
    assert "\r" not in instruction
    assert prep.render(cfg["agent"]["instance_template"], task=target.read_text()) == (
        "guided\n" + text + "\nsubmit"
    )
    assert sig == [prep.sha("system"), prep.sha("guided\n" + text + "\nsubmit")]
    with pytest.raises(ValueError, match="reserved"):
        prep.messages(src, cfg, "reserved " + prep.CR)
    cfg["agent"]["instance_template"] += "added workflow"
    with pytest.raises(ValueError, match="would change"):
        prep.messages(src, cfg, text)


def test_reference_detects_round_drift(tmp_path):
    source = overlay()
    cfg = prep.agent_config(source)
    cfg["model"]["model_name"] = prep.MODEL
    for rnd in (1, 2):
        d = tmp_path / f"round{rnd}/original/owner__name-1"
        d.mkdir(parents=True)
        (d / "swe_cc_summary.json").write_text("{}")
        (d / "trajectory.json").write_text(
            json.dumps(
                {
                    "info": {"config": cfg, "mini_version": prep.VERSION},
                    "messages": [
                        {"role": "system", "content": "hello"},
                        {"role": "user", "content": f"modified {rnd}"},
                    ],
                }
            )
        )
    with pytest.raises(ValueError, match="drift"):
        prep.captured_hashes(tmp_path, source)


def test_official_replay_preserves_failures_and_rejects_stale_input(
    tmp_path, monkeypatch
):
    iid = "owner__repo-123"
    case = tmp_path / "runs/round1/original" / iid
    case.mkdir(parents=True)
    patch = case / "patch.diff"
    patch.write_text("different from a gold patch\n")
    data = tmp_path / "data.jsonl"
    data.write_text(json.dumps({"instance_id": iid, "patch": "gold"}))
    assert not list(case.glob("*summary*"))
    with pytest.raises(ValueError, match="No graded"):
        grade.sources(tmp_path / "runs", data)
    (case / "swe_cc_summary.json").write_text(
        json.dumps({"instance_id": iid, "resolved": True, "eval_report_valid": True})
    )
    _, inventory = grade.sources(tmp_path / "runs", data)
    assert inventory == {("round1", iid): patch}
    args = patch, data, tmp_path / "out", "round1", iid, grade.digest(data), "image"
    calls = []

    def harness(argv, *, cwd, **_):
        assert argv[1:3] == ["-m", "swebench.harness.run_evaluation"]
        assert argv[argv.index("--dataset_name") + 1] == str(data)
        assert (
            json.loads((cwd / "predictions.json").read_text())[0]["model_patch"]
            == patch.read_text()
        )
        calls.append(cwd)
        if len(calls) == 1:
            return subprocess.CompletedProcess(argv, 0)  # No report is not a zero.
        dest = (
            cwd
            / "logs/run_evaluation"
            / cwd.name
            / grade.MODEL.replace("/", "__")
            / iid
        )
        dest.mkdir(parents=True)
        (dest / "report.json").write_text(
            json.dumps(
                {
                    iid: {
                        "patch_exists": True,
                        "patch_successfully_applied": True,
                        "resolved": False,
                    }
                }
            )
        )

    monkeypatch.setattr(grade.subprocess, "run", harness)
    with pytest.raises(RuntimeError, match="No official report"):
        grade.replay(*args)
    record = grade.replay(*args)
    assert record["resolved"] is False and record["previous_resolved"] is True
    assert grade.replay(*args) == record and len(set(calls)) == 2
    patch.write_text("changed")
    with pytest.raises(ValueError, match="Provenance"):
        grade.replay(*args)


def test_pairing_keeps_gaps_and_compares_each_test(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(BASE / "parity"))
    pairing = load_helper("compare")
    iid = "example__project-7"
    data = tmp_path / "data.jsonl"
    data.write_text(json.dumps({"instance_id": iid}))
    runs, out = tmp_path / "runs", tmp_path / "out"
    buckets = ["FAIL_TO_PASS", "PASS_TO_PASS", "FAIL_TO_FAIL", "PASS_TO_FAIL"]

    def report(ok):
        status = {key: {"success": [], "failure": []} for key in buckets}
        status["FAIL_TO_PASS"]["success" if ok else "failure"].append("test_fix")
        return json.dumps(
            {
                iid: {
                    "patch_exists": True,
                    "patch_successfully_applied": True,
                    "resolved": ok,
                    "tests_status": status,
                }
            }
        )

    def harness(argv, *, cwd, **_):
        dst = (
            cwd
            / "logs/run_evaluation"
            / cwd.name
            / grade.MODEL.replace("/", "__")
            / iid
        )
        dst.mkdir(parents=True)
        (dst / "report.json").write_text(report(cwd.parents[1].name != "round2"))

    monkeypatch.setattr(grade.subprocess, "run", harness)
    for rnd in ("round1", "round2", "round3"):
        path = runs / rnd / "original" / iid
        path.mkdir(parents=True)
        patch = path / "patch.diff"
        patch.write_text(f"patch {rnd}\n")
        (path / "swe_cc_summary.json").write_text(
            json.dumps(
                {"instance_id": iid, "resolved": True, "eval_report_valid": True}
            )
        )
        (path / "eval_report.json").write_text(report(True))
        if rnd == "round2":
            partial = pairing.compare(runs, data, out)
            assert [r["state"] for r in partial["rows"]] == [
                "scored",
                "pending",
                "no_input",
            ]
            assert not partial["complete"] and not partial["estimates"]
        grade.replay(patch, data, out, rnd, iid, grade.digest(data), "image")

    full = pairing.compare(runs, data, out)
    assert full["complete"]
    assert full["estimates"]["official"]["sample_sem_pct"] == pytest.approx(100 / 3)
    assert full["rows"][1]["changes"] == [
        {
            "bucket": "FAIL_TO_PASS",
            "test": "test_fix",
            "old": "success",
            "official": "failure",
        }
    ]
    p = out / full["rows"][1]["report"]
    p.write_text(report(True))
    with pytest.raises(ValueError, match="provenance"):
        pairing.compare(runs, data, out)


def test_new_submission_receipts_require_matching_patch_and_trajectory(tmp_path):
    iid = "a__b-1"
    data = tmp_path / "test.jsonl"
    data.write_text(json.dumps({"instance_id": iid}) + "\n")
    source = tmp_path / "round1" / "original" / iid
    source.mkdir(parents=True)
    patch = source / "patch.diff"
    patch.write_text("patch")
    trajectory = source / "trajectory.json"
    trajectory.write_text("{}")
    (source / "submission.json").write_text(
        json.dumps(
            {
                "instance_id": iid,
                "patch_sha256": grade.digest(patch),
                "trajectory_sha256": grade.digest(trajectory),
            }
        )
    )
    assert grade.sources(tmp_path, data, submitted=True)[1] == {("round1", iid): patch}
    with pytest.raises(ValueError):
        grade.sources(tmp_path, data)
    for target in [patch, trajectory]:
        original = target.read_bytes()
        target.write_text("changed")
        with pytest.raises(ValueError, match="Stale submission"):
            grade.sources(tmp_path, data, submitted=True)
        target.write_bytes(original)
