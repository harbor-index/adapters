import hashlib
import io
import os
import runpy
import tomllib

import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from PIL import Image

from mindedit_bench import adapter
from mindedit_bench.adapter import TEMPLATE, MindEditBenchAdapter, parity_ids
from parity.original import extract_answer

score = runpy.run_path(str(TEMPLATE / "tests/grade.py"))["score"]


def jpeg(red):
    stream = io.BytesIO()
    Image.new("RGB", (3, 4), (red, 0, 0)).save(stream, format="JPEG")
    return stream.getvalue()


@pytest.fixture()
def snapshot(tmp_path, monkeypatch):
    path = tmp_path / "data/example.parquet"
    path.parent.mkdir()
    rows = [
        {
            "id": f"L1_{i:04}",
            "task": "example",
            "question": "Where is the {lamp} – left or right?",
            "choices": ["A. Left", "B. Right"],
            "answer": "B",
            **{
                f"view{n}": {"bytes": jpeg(n * 70), "path": "private.jpg"}
                for n in range(1, 4)
            },
        }
        for i in range(1, 5)
    ]
    pq.write_table(pa.Table.from_pylist(rows), path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(adapter, "CONFIGS", {"example": (4, 2, digest)})
    return rows


def test_conversion(snapshot, tmp_path):
    output = tmp_path / "out"
    converter = MindEditBenchAdapter(
        output, task_ids=["l1-0002", "L1_0001"], limit=1, source_dir=tmp_path
    )
    assert converter.run() == 1
    task = output / "l1-0002"
    config = tomllib.loads((task / "task.toml").read_text())
    assert config["task"]["name"] == "mindedit-bench/l1-0002"
    assert len(config["task"]["authors"]) == 9
    assert config["metadata"]["source_id"] == "L1_0002"
    env = task / "environment"
    assert {p.name for p in env.iterdir()} == {
        "Dockerfile",
        "docker-compose.yaml",
        "question.txt",
        "view1.jpg",
        "view2.jpg",
        "view3.jpg",
    }
    for n in range(1, 4):
        assert (env / f"view{n}.jpg").read_bytes() == snapshot[1][f"view{n}"]["bytes"]
    text = snapshot[1]["question"] + "\n\nA. Left\nB. Right"
    assert (env / "question.txt").read_text() == text
    assert text in (task / "instruction.md").read_text()
    assert (task / "tests/expected.txt").read_text().strip() == "B"
    assert "'B'" in (task / "solution/solve.sh").read_text()
    with pytest.raises(FileExistsError):
        converter.run()
    converter.overwrite = True
    assert converter.run() == 1
    with pytest.raises(FileExistsError):
        MindEditBenchAdapter(output, limit=1, overwrite=True, source_dir=tmp_path).run()


def test_sampling_and_filter_validation(snapshot, tmp_path):
    ids = [row["id"] for row in snapshot]
    assert parity_ids(ids, 2) == parity_ids(ids[::-1], 2)
    output = tmp_path / "subset"
    assert MindEditBenchAdapter(output, source_dir=tmp_path, split="parity").run() == 2
    assert {p.name for p in output.iterdir()} == {
        adapter.task_name(uid) for uid in parity_ids(ids, 2)
    }
    for kwargs in [
        {"task_ids": ["L1_0001", "l1-0001"]},
        {"task_ids": ["L1_9999"]},
        {"limit": 0},
    ]:
        with pytest.raises(ValueError):
            MindEditBenchAdapter(output, source_dir=tmp_path, **kwargs).run()
    (tmp_path / "data/example.parquet").write_bytes(b"truncated")
    with pytest.raises(ValueError, match="Checksum"):
        MindEditBenchAdapter(output, source_dir=tmp_path).run()


@pytest.mark.parametrize(
    "response,expected",
    [
        ("B", 1),
        ("  B\n", 1),
        ("Final answer: (B).", 1),
        ("**B**", 1),
        ("Explanation here\nAnswer: B", 1),
        ("A", 0),
        ("", 0),
        ("b", 0),
        ("A or B", 0),
        ("A\nB", 0),
        ("B\nA", 0),
        ("B and C", 0),
        ("B\nExplanation", 0),
        ("AB", 0),
        ("B. the answer", 0),
        ("Y", 0),
    ],
)
def test_scoring(tmp_path, response, expected):
    answer = tmp_path / "answer.txt"
    answer.write_text(response)
    assert score(answer, "B") == expected
    assert (extract_answer(response) == "B") == bool(expected)


def test_bad_artifacts(tmp_path):
    answer = tmp_path / "answer.txt"
    assert score(answer, "B") == score(tmp_path, "B") == 0
    for data in (b"B" + b" " * 65536, b"\xffB"):
        answer.write_bytes(data)
        assert score(answer, "B") == 0
    link = tmp_path / "link"
    answer.write_text("B")
    link.symlink_to(answer)
    assert score(link, "B") == 0
    pipe = tmp_path / "pipe"
    os.mkfifo(pipe)
    assert score(pipe, "B") == 0
