import io

import pytest
from PIL import Image

from mmmu_pro.adapter import MMMUProAdapter


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (2, 2)).save(buf, format="PNG")
    return buf.getvalue()


def test_failed_task_leaves_nothing_and_rerun_writes_it(tmp_path):
    row = {"id": "validation_Art_1", "subject": "Art", "question": "<image 1> Which one?", "options": "['A1', 'B1']", "answer": "A", "image_1": {"bytes": b"not an image"}}
    adapter = MMMUProAdapter(tmp_path)
    with pytest.raises(Exception):
        adapter._write_task("standard", row, "standard-validation-art-1", "Easy")
    assert list(tmp_path.iterdir()) == []

    row["image_1"] = {"bytes": png()}
    task_dir = adapter._write_task("standard", row, "standard-validation-art-1", "Easy")
    assert task_dir == tmp_path / "standard-validation-art-1"
    assert (task_dir / "tests" / "config.json").exists()
    assert [p.name for p in tmp_path.iterdir()] == ["standard-validation-art-1"]


def test_tag_without_image_fails(tmp_path):
    row = {"id": "validation_Art_1", "subject": "Art", "question": "<image 1> Which one?", "options": "['A1', 'B1']", "answer": "A", "image_1": None}
    with pytest.raises(ValueError, match="<image 1> has no image data"):
        MMMUProAdapter(tmp_path)._write_task("standard", row, "standard-validation-art-1", "Easy")
    assert list(tmp_path.iterdir()) == []


def test_run_removes_stale_staging_dirs(tmp_path, monkeypatch):
    stale = tmp_path / ".standard-validation-art-1.partial"
    stale.mkdir()
    (stale / "task.toml").write_text("")
    done = tmp_path / "standard-validation-art-2"
    done.mkdir()

    class Empty(list):
        def select_columns(self, columns):
            return self

    monkeypatch.setattr(MMMUProAdapter, "_load", lambda self, setting: Empty())
    assert MMMUProAdapter(tmp_path).run() == []
    assert list(tmp_path.iterdir()) == [done]
