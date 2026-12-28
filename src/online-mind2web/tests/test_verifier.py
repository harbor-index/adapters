"""Regression tests for the WebJudge verifier (task-template/tests/webjudge/run_webjudge.py).

They cover agent output that must score 0 rather than end the verifier without a reward.
The judge itself is stubbed, so no model API is called.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from PIL import Image

WEBJUDGE = Path(__file__).resolve().parents[1] / "src/online_mind2web/task-template/tests/webjudge"
sys.path.insert(0, str(WEBJUDGE))

import run_webjudge  # noqa: E402

TASK = {"task_id": "t1", "confirmed_task": "Find something."}


def make_submission(tmp_path: Path, shots: list[Image.Image], **overrides) -> Path:
    traj = tmp_path / "t1"
    (traj / "trajectory").mkdir(parents=True)
    steps = []
    for i, img in enumerate(shots):
        name = f"{i:04d}.png"
        img.save(traj / "trajectory" / name)
        action = "TASK_COMPLETE -> ANSWER: x" if i == len(shots) - 1 else f"CLICK {i}"
        steps.append({"step": i, "thought": None, "action": action, "screenshot": name})
    result = {"schema_version": "online-mind2web-v2", "task_id": "t1", "action_history": steps}
    result.update(overrides)
    (traj / "result.json").write_text(json.dumps(result))
    return traj


def load(traj: Path) -> dict:
    return json.loads((traj / "result.json").read_text())


def rgb(w: int = 8, h: int = 8) -> Image.Image:
    return Image.new("RGB", (w, h))


def test_valid_submission_passes(tmp_path):
    traj = make_submission(tmp_path, [rgb(), rgb()])
    assert run_webjudge.validate(load(traj), traj, TASK) == []


@pytest.mark.parametrize("root", [[], None, "x", 3])
def test_non_object_root_is_invalid(tmp_path, root):
    assert run_webjudge.validate(root, tmp_path, TASK) == ["result.json must be a JSON object"]


def test_missing_screenshot_name_is_invalid_not_a_crash(tmp_path):
    traj = make_submission(tmp_path, [rgb(), rgb()])
    result = load(traj)
    result["action_history"][1]["screenshot"] = None
    errors = run_webjudge.validate(result, traj, TASK)
    assert any("bad screenshot name None" in e for e in errors)


def test_null_final_action_is_invalid_not_a_crash(tmp_path):
    traj = make_submission(tmp_path, [rgb(), rgb()])
    result = load(traj)
    result["action_history"][-1]["action"] = None
    errors = run_webjudge.validate(result, traj, TASK)
    assert errors == ["step 1: missing action"]


def test_non_dict_step_is_invalid_not_a_crash(tmp_path):
    traj = make_submission(tmp_path, [rgb()])
    result = load(traj)
    result["action_history"].append("not a step")
    assert run_webjudge.validate(result, traj, TASK) == ["step 1: not an object"]


def test_corrupt_screenshot_is_invalid(tmp_path):
    traj = make_submission(tmp_path, [rgb(), rgb()])
    (traj / "trajectory" / "0001.png").write_bytes(b"\x89PNG\r\n\x1a\nnot really")
    errors = run_webjudge.validate(load(traj), traj, TASK)
    assert any("not a valid image" in e for e in errors)


def test_decompression_bomb_is_invalid(tmp_path, monkeypatch):
    traj = make_submission(tmp_path, [rgb(), rgb(100, 100)])
    # Pillow raises DecompressionBombError above 2 x MAX_IMAGE_PIXELS.
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    errors = run_webjudge.validate(load(traj), traj, TASK)
    assert errors == ["step 1: screenshot 0001.png is not a valid image (DecompressionBombError)"]


@pytest.mark.parametrize("mode", ["P", "LA", "I;16"])
def test_other_modes_are_converted_for_the_jpeg_encoder(tmp_path, mode):
    import utils

    src = tmp_path / "in.png"
    Image.new(mode, (8, 8)).save(src)
    out = tmp_path / "out"
    out.mkdir()
    [fixed] = run_webjudge.jpeg_safe([str(src)], out)
    assert Path(fixed).parent == out
    assert utils.encode_image(Image.open(fixed))


def test_oversize_screenshot_is_downscaled(tmp_path, monkeypatch):
    monkeypatch.setattr(run_webjudge, "MAX_JPEG_SIDE", 1000)
    src = tmp_path / "tall.png"
    rgb(100, 1500).save(src)
    out = tmp_path / "out"
    out.mkdir()
    [fixed] = run_webjudge.jpeg_safe([str(src)], out)
    with Image.open(fixed) as img:
        assert max(img.size) <= 1000
        assert img.size[1] > img.size[0]  # aspect ratio kept


def test_normal_screenshots_are_passed_through(tmp_path):
    src = tmp_path / "ok.png"
    rgb().save(src)
    assert run_webjudge.jpeg_safe([str(src)], tmp_path) == [str(src)]


def run_main(tmp_path: Path, traj: Path, monkeypatch, judge_label: int = 1) -> tuple[int, Path]:
    """Run main() with the judge stubbed out; return (exit code, verifier dir)."""
    calls = {}

    async def fake_eval(task, actions, paths, model, threshold):
        calls["paths"] = paths
        return ["msg"], "text", "sys", [], "key points"

    class FakeEngine:
        def __init__(self, **kwargs):
            pass

        def generate(self, messages):
            return [f'Status: "{"success" if judge_label else "failure"}"']

    monkeypatch.setattr(run_webjudge, "WebJudge_Online_Mind2Web_eval", fake_eval)
    monkeypatch.setattr(run_webjudge, "OpenaiEngine", FakeEngine)
    task_json = tmp_path / "task.json"
    task_json.write_text(json.dumps(TASK))
    vdir = tmp_path / "verifier"
    vdir.mkdir()
    argv = ["run_webjudge.py", "--task-json", str(task_json), "--trajectory-dir", str(traj),
            "--output", str(vdir / "webjudge_result.json"), "--reward-file", str(vdir / "reward.txt")]
    monkeypatch.setattr(sys, "argv", argv)
    return run_webjudge.main(), vdir


def test_main_scores_a_judged_success(tmp_path, monkeypatch):
    traj = make_submission(tmp_path, [rgb(), rgb()])
    rc, vdir = run_main(tmp_path, traj, monkeypatch, judge_label=1)
    assert rc == 0
    assert (vdir / "reward.txt").read_text() == "1\n"


@pytest.mark.parametrize("breakage", ["bomb", "null_action", "missing_name", "list_root"])
def test_main_scores_zero_for_bad_agent_output(tmp_path, monkeypatch, breakage):
    traj = make_submission(tmp_path, [rgb(), rgb(100, 100)])
    result = load(traj)
    if breakage == "bomb":
        monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1000)
    elif breakage == "null_action":
        result["action_history"][-1]["action"] = None
    elif breakage == "missing_name":
        result["action_history"][0]["screenshot"] = None
    elif breakage == "list_root":
        result = []
    (traj / "result.json").write_text(json.dumps(result))
    rc, vdir = run_main(tmp_path, traj, monkeypatch)
    assert rc == 0
    assert (vdir / "reward.txt").read_text() == "0\n"


def test_main_scores_oversize_screenshot_instead_of_failing(tmp_path, monkeypatch):
    monkeypatch.setattr(run_webjudge, "MAX_JPEG_SIDE", 1000)
    traj = make_submission(tmp_path, [rgb(), rgb(100, 1500)])
    rc, vdir = run_main(tmp_path, traj, monkeypatch, judge_label=1)
    assert rc == 0
    assert (vdir / "reward.txt").read_text() == "1\n"
