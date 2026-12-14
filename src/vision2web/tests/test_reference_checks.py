import hashlib
import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location(
    "reference_checks", Path(__file__).parents[1] / "tools/reference_checks.py"
)
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def test_provenance_requires_both_replays_match_receipt(tmp_path):
    generated, native = tmp_path / "harbor", tmp_path / "native"
    native.mkdir()
    collected = tmp_path / "collected"
    collected.mkdir()
    (generated / "solution/reference").mkdir(parents=True)
    for root in (native, collected, generated / "solution/reference"):
        (root / "start.sh").write_text("exit 0\n")
    digest = hashlib.sha256(b"exit 0\n").hexdigest()
    provenance = {
        "task": "frontend/example",
        "dataset_revision": "example",
        "reference_files": {"start.sh": digest},
    }
    (generated / "provenance.json").write_text(json.dumps(provenance))
    receipt = {
        "task": "frontend/example",
        "submission": "candidate+A",
        "code_revision": "pinned",
        "dataset_revision": "example",
        "candidate_files": [{"path": "start.sh", "sha256": digest}],
    }
    source = audit.check_source("frontend/example", receipt, generated, native, collected)
    assert (
        source["verified_files"] == 1 and "candidate%2BA/frontend/example" in source["source_url"]
    )
    (native / "start.sh").write_text("exit 1\n")
    with pytest.raises(ValueError, match="Reference file differs"):
        audit.check_source("frontend/example", receipt, generated, native, collected)


def test_rgb_changes_count_pixels_and_not_channels(tmp_path):
    # Import Pillow only for pixel-level comparisons. The reference archive uses PNG.
    image = pytest.importorskip("PIL.Image")
    left, right = tmp_path / "left.png", tmp_path / "right.png"
    original = image.new("RGB", (3, 2))
    original.save(left)
    other = original.copy()
    other.putpixel((1, 1), (1, 1, 1))
    other.save(right)
    result = audit.image_comparison(left, right)
    assert result["changed_rgb_pixels"] == 1 and result["difference_box"] == [1, 1, 2, 2]
    assert not result["identical_png"] and result["total_pixels"] == 6
    original.save(right, compress_level=0)
    assert audit.image_comparison(left, right)["changed_rgb_pixels"] == 0


def test_design_pin_rejects_mismatched_or_jointly_replaced_inputs(tmp_path, monkeypatch):
    monkeypatch.setattr(audit, "ADAPTER", tmp_path)
    pins = tmp_path / "src/vision2web/data/input-sha256.json"
    pins.parent.mkdir(parents=True)
    name = "prototypes/home.jpg"
    digest = hashlib.sha256(b"design").hexdigest()
    inventory = {name: digest}
    task = "webpage/example"
    info = {"task": task, "source_files": inventory}
    pin = hashlib.sha256(json.dumps(inventory, sort_keys=True).encode()).hexdigest()
    pins.write_text(json.dumps({task: pin}))
    a, b = tmp_path / "native", tmp_path / "verifier"
    for root in (a, b):
        (root / name).parent.mkdir(parents=True)
        (root / name).write_bytes(b"design")
    assert audit.check_designs(info, a, b, ["home"]) == {"home": digest}
    (b / name).write_bytes(b"replacement")
    with pytest.raises(ValueError, match="Design differs"):
        audit.check_designs(info, a, b, ["home"])
    (a / name).write_bytes(b"replacement")
    inventory[name] = audit.sha(a / name)
    with pytest.raises(ValueError, match="Unpinned design inventory"):
        audit.check_designs(info, a, b, ["home"])


def test_committed_reference_summary_agrees_with_its_details():
    summary = audit.load(audit.ADAPTER / "validation/reference-checks.json")
    same_png = different_scores = 0
    for task in summary["tasks"].values():
        original, harbor = task["original"], task["harbor"]
        assert set(task["design_sha256"]) == set(task["screenshots"])
        matched = {k for k, v in original["png_sha256"].items() if v == harbor["png_sha256"][k]}
        assert matched == {k for k, v in task["screenshots"].items() if v["identical_png"]}
        changed = sum(
            original["prototype_scores"][k] != harbor["prototype_scores"][k] for k in matched
        )
        assert task["identical_png_pairs_with_different_scores"] == changed
        same_png += len(matched)
        different_scores += changed
        assert task["identical_png_pairs"] == sum(
            x["identical_png"] for x in task["screenshots"].values()
        )
        cases = [c for c in task["case_verdicts"].values() if c["scored"]]
        counts = task["case_counts"]
        assert counts["scored"] == len(cases)
        assert counts["scored_verdicts_matching"] == sum(
            c["original"] == c["harbor"] for c in cases
        )
        for side in ("original", "harbor"):
            row = task[side]
            assert counts[f"{side}_passed"] == sum(c[side] == "Pass" for c in cases)
            if cases:
                assert row["functional"] == counts[f"{side}_passed"] / len(cases)
                assert row["reward"] == pytest.approx((row["visual"] + row["functional"]) / 2)
            else:
                assert row["functional"] is None and row["reward"] == row["visual"]
    assert summary["totals"]["identical_png_pairs"] == same_png
    assert summary["totals"]["identical_png_pairs_with_different_scores"] == different_scores
