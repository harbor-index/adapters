import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from pyrite.adapter import _sanitize_pose, load_cohort_ids, render_prompt


def test_sanitize_pose_strips_quality_line():
    text = "atoms [1]: C0\nquality/analysis: rmsd=0.5 lddt_pli=0.9\ncoords: C0 0,0,0"
    out = _sanitize_pose(text)
    assert "quality/analysis" not in out
    assert "rmsd" not in out
    assert "coords" in out


def test_cohort_size():
    ids = load_cohort_ids()
    assert len(ids) == 150
    assert len(set(ids)) == 150
