"""Fixture-only checks of the ungraded startup diagnostic."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest
from PIL import Image

SPEC = importlib.util.spec_from_file_location(
    "capture", Path(__file__).parents[1] / "tools/capture.py"
)
capture = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(capture)


@pytest.fixture
def sample(tmp_path):
    task, out = tmp_path / "task", tmp_path / "out"
    data = task / "tests/data/frontend/demo"
    data.mkdir(parents=True)
    out.mkdir()
    (task / "tests/task.json").write_text('{"id":"frontend/demo"}')
    workflow = [{"content": ["click"], "prototype": {"after": {"idx": 1}}}]
    (data / "workflow.json").write_text(json.dumps(workflow))
    receipt = {
        "mode": "capture-only",
        "task": "frontend/demo",
        "deployed": True,
        "captures": [],
        "benchmark_reward": None,
        "model_calls": 0,
    }
    (out / "capture.json").write_text(json.dumps(receipt))
    return task, out, receipt


def test_only_later_checkpoints(sample):
    task, out, receipt = sample
    assert capture.check_capture(task, out) == receipt
    (out / "reward.json").write_text('{"reward":1}')
    with pytest.raises(ValueError, match="ungraded"):
        capture.check_capture(task, out)


@pytest.mark.parametrize(
    "change",
    [
        {"deployed": False},
        {"deployed": 1},
        {"task": "frontend/other"},
        {"model_calls": 1},
        {"model_calls": False},
        {"benchmark_reward": 0},
    ],
)
def test_reject_other_receipts(sample, change):
    task, out, receipt = sample
    (out / "capture.json").write_text(json.dumps(receipt | change))
    with pytest.raises(ValueError, match="ungraded"):
        capture.check_capture(task, out)


def test_requires_exact_initial_images(sample, capsys):
    task, out, receipt = sample
    workflow = task / "tests/data/frontend/demo/workflow.json"
    steps = json.loads(workflow.read_text())
    steps[0]["prototype"]["home"] = {"idx": 0}
    workflow.write_text(json.dumps(steps))
    receipt["captures"] = [{"workflow": 0, "names": ["home"], "exit_code": 0}]
    (out / "capture.json").write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="images"):
        capture.check_capture(task, out)
    images = out / "evaluation/test_results/prototypes"
    images.mkdir(parents=True)
    Image.new("RGB", (2, 2)).save(images / "home_actual.png")
    assert capture.check_capture(task, out) == receipt
    assert "frontend/demo/home_actual.png is a single color" in capsys.readouterr().err
    image = Image.new("RGB", (2, 2))
    image.putpixel((1, 1), (255, 0, 0))
    image.save(images / "home_actual.png")
    assert capture.check_capture(task, out) == receipt
    assert not capsys.readouterr().err
    (images / "home_actual.png").write_bytes(b"truncated")
    with pytest.raises(OSError):
        capture.check_capture(task, out)


def test_recheck_saved_wrapper_receipt_without_docker(sample, monkeypatch, capsys):
    task, out, receipt = sample
    receipt.update(wall_seconds=7.1, container_image="demo", network="none", cpus=1, memory_mb=1536)
    path = out / "capture.json"
    path.write_text(json.dumps(receipt))
    before = path.read_bytes()
    monkeypatch.setattr(
        sys, "argv", ["capture", str(task), "--output-dir", str(out), "--check-only"]
    )
    monkeypatch.setattr(capture.subprocess, "run", lambda *a, **k: pytest.fail("unexpected Docker"))
    capture.main()
    assert path.read_bytes() == before
    assert json.loads(capsys.readouterr().out) == receipt
    (out / "metrics.json").write_text("{}")
    with pytest.raises(ValueError, match="ungraded"):
        capture.main()


def test_prevent_stale_capture_before_docker(sample, monkeypatch):
    task, out, _ = sample
    script = task / "solution/reference/start.sh"
    script.parent.mkdir(parents=True)
    script.touch()
    monkeypatch.setattr(sys, "argv", ["capture", str(task), "--output-dir", str(out)])
    monkeypatch.setattr(capture.subprocess, "run", lambda *a, **k: pytest.fail("unexpected Docker"))
    with pytest.raises(SystemExit) as exc:
        capture.main()
    assert exc.value.code == 2
