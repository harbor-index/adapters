import hashlib
import io
import json
import os
import random
import runpy
import tomllib
from collections import Counter

import pytest
from PIL import Image

from jigshape import adapter
from jigshape.adapter import JigShapeAdapter, parity_ids, validate_reference
from parity.original import score

judge = runpy.run_path(str(adapter.ROOT / "task-template/tests/grade.py"))
grade = judge["grade"]
read_answer = judge["read_answer"]


def puzzle(n=4, uid="DIV2K_0001"):
    positions = {str(i): list(divmod(i, n)) for i in range(n * n)}
    shapes = {
        key: {
            "top": "blank" if r else "flat",
            "bottom": "tab" if r + 1 < n else "flat",
            "left": "tab" if c else "flat",
            "right": "blank" if c + 1 < n else "flat",
        }
        for key, (r, c) in positions.items()
    }
    return {
        "instance_id": uid,
        "grid_size": n,
        "n_pieces": n * n,
        "edge_signatures": shapes,
        "id_to_position": positions,
    }


def test_sampling():
    ids = [
        f"{kind}_{i}"
        for kind, num in (("DIV2K", 12), ("DIV8K", 16), ("Unsplash", 222))
        for i in range(num)
    ]
    selected = parity_ids(ids)
    assert selected == parity_ids(ids[::-1])
    assert Counter(k.split("_")[0] for k in selected) == {
        "DIV2K": 1,
        "DIV8K": 2,
        "Unsplash": 22,
    }


@pytest.fixture()
def source(tmp_path, monkeypatch):
    names = [f"DIV2K_{i:04d}" for i in range(1, 251)]
    splits = {"train": ["train"], "validation": names, "test": ["held-out"]}
    index = tmp_path / "split_index.json"
    index.write_text(json.dumps({"splits": splits}))
    monkeypatch.setattr(
        adapter, "INDEX_SHA256", hashlib.sha256(index.read_bytes()).hexdigest()
    )
    digests = {}
    buf = io.BytesIO()
    Image.new("RGB", (80, 90)).save(buf, format="PNG")
    for n in adapter.GRIDS:
        source = tmp_path / "validation" / f"grid_{n}x{n}" / names[0]
        source.mkdir(parents=True)
        layout = buf.getvalue()
        gt = json.dumps(puzzle(n, names[0])).encode()
        (source / "layout.png").write_bytes(layout)
        (source / "ground_truth.json").write_bytes(gt)
        digests[f"g{n:02d}-0001"] = [
            hashlib.sha256(b).hexdigest() for b in (layout, gt)
        ]
    monkeypatch.setattr(adapter, "CHECKSUMS", digests)
    return tmp_path


@pytest.mark.parametrize("n", adapter.GRIDS)
def test_conversion(source, n):
    output = source / "out"
    uid = f"grid_{n}x{n}/DIV2K_0001"
    converter = JigShapeAdapter(output, task_ids=[uid], source_dir=source)
    assert converter.run() == 1
    target = output / f"g{n:02d}-0001"
    config = tomllib.loads((target / "task.toml").read_text())
    assert config["task"]["name"] == f"jigshape/{target.name}"
    assert len(config["task"]["authors"]) == 14
    assert config["metadata"]["source_id"] == uid
    assert config["artifacts"] == ["/app/answer.json"]
    assert config["verifier"]["environment_mode"] == "separate"
    assert config["agent"]["user"] == "agent"
    env = target / "environment"
    assert {p.name for p in env.iterdir()} == {
        "layout.png",
        "system.txt",
        "question.txt",
        "Dockerfile",
        "docker-compose.yaml",
    }
    assert (env / "layout.png").read_bytes() == (
        source / "validation" / uid / "layout.png"
    ).read_bytes()
    question = (env / "question.txt").read_text()
    assert f"{n}x{n}" in question and f"0 to {n * n - 1}." in question
    assert question in (target / "instruction.md").read_text()
    assert uid not in (target / "instruction.md").read_text()
    ref = json.loads((target / "tests/reference.json").read_text())
    assert set(ref) == {"id_to_position", "grid_size", "edge_signatures"}
    expected = json.dumps(ref["id_to_position"], sort_keys=True, separators=(",", ":"))
    assert "'" + expected + "'" in (target / "solution/solve.sh").read_text()
    assert grade(expected, ref) == {
        "piece_accuracy": 1,
        "exact_match": 1,
        "adjacency_accuracy": 1,
        "shape_compatibility": 1,
        "valid_grid": True,
    }
    with pytest.raises(FileExistsError):
        converter.run()
    converter.overwrite = True
    assert converter.run() == 1
    (source / "validation" / uid / "layout.png").write_bytes(b"changed")
    with pytest.raises(ValueError, match="Checksum mismatch"):
        converter.run()
    assert (env / "layout.png").read_bytes() != b"changed"


def test_filters(source):
    out = source / "out"
    assert (
        JigShapeAdapter(
            out, source_dir=source, task_ids=["g08-0001", "g04-0001"], limit=1
        ).run()
        == 1
    )
    assert [p.name for p in out.iterdir()] == ["g08-0001"]
    for ids in (
        ["test/DIV2K_0001"],
        ["g04-0001", "grid_4x4/DIV2K_0001"],
        ["../train"],
        ["g32-0001"],
    ):
        with pytest.raises(ValueError):
            JigShapeAdapter(out, source_dir=source, task_ids=ids).run()
    with pytest.raises(FileExistsError):
        JigShapeAdapter(out, source_dir=source, overwrite=True, limit=1).run()


def test_reject_split_overlap(source, monkeypatch):
    file = source / "split_index.json"
    data = json.loads(file.read_text())
    data["splits"]["test"].append(data["splits"]["validation"][0])
    file.write_text(json.dumps(data))
    monkeypatch.setattr(
        adapter, "INDEX_SHA256", hashlib.sha256(file.read_bytes()).hexdigest()
    )
    with pytest.raises(ValueError, match="overlapping"):
        adapter.load_ids(source)


@pytest.mark.parametrize(
    "error", ["boundary", "neighbor", "duplicate", "missing", "boolean", "id"]
)
def test_invalid_source(error):
    ref = puzzle()
    if error == "boundary":
        ref["edge_signatures"]["0"]["top"] = "tab"
    elif error == "neighbor":
        ref["edge_signatures"]["0"]["right"] = "tab"
    elif error == "duplicate":
        ref["id_to_position"]["0"] = [0, 1]
    elif error == "missing":
        del ref["edge_signatures"]["2"]
    elif error == "boolean":
        ref["id_to_position"]["0"] = [False, 0]
    else:
        ref["instance_id"] = "different"
    with pytest.raises(ValueError):
        validate_reference(ref, "DIV2K_0001", 4)


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[]",
        "{}",
        "null",
        "{",
        "{} {}",
        "true",
        '{"0":[true,0]}',
        '{"0":[0.0,0]}',
        '{"0":[-1,0]}',
        '{"0":[0,4]}',
        '{"0":[0,0],"0":[0,0]}',
        '{"0":[0,0],"16":[0,1]}',
        '{"0":[NaN,0]}',
        '{"0":["0","0"]}',
        '{"0":[0]}',
        '{"0":[0,0,1]}',
        '{"00":[0,0]}',
        'Here is the answer: {"0":[0,0]}',
    ],
)
def test_invalid_response(text):
    ref = puzzle()
    assert grade(text, ref) == score(text, ref) == judge["ZERO"]


def test_partial_and_colliding_predictions():
    ref = puzzle()
    for obj in ({"0": [0, 0], "1": [0, 1]}, {"0": [0, 0], "1": [0, 1], "6": [0, 0]}):
        result = grade(json.dumps(obj), ref)
        assert result["piece_accuracy"] == 2 / 16
        assert result["adjacency_accuracy"] == 1 / 24
        assert result["shape_compatibility"] == 0
        assert not result["valid_grid"] and not result["exact_match"]


@pytest.mark.parametrize("n", adapter.GRIDS)
def test_shuffled_and_reversed(n):
    ref = puzzle(n)
    truth = ref["id_to_position"]
    rotated = {k: [n - r - 1, n - c - 1] for k, (r, c) in truth.items()}
    values = grade(json.dumps(rotated), ref)
    assert values["piece_accuracy"] == 0 and values["adjacency_accuracy"] == 1
    assert values["shape_compatibility"] < 1
    rng = random.Random(n)
    for _ in range(4):
        positions = list(truth.values())
        rng.shuffle(positions)
        text = json.dumps(dict(zip(truth, positions, strict=True)))
        assert grade(text, ref) == score(text, ref)


def test_unsafe_file_types(tmp_path):
    path = tmp_path / "answer.json"
    assert read_answer(path) == read_answer(tmp_path) == ""
    path.symlink_to(tmp_path)
    assert read_answer(path) == ""
    path.unlink()
    os.mkfifo(path)
    assert read_answer(path) == ""
    path.unlink()
    for raw in [b"\xff", b" " * judge["MAX_SIZE"] + b"{}"]:
        path.write_bytes(raw)
        assert read_answer(path) == ""
    path.write_text("{}")
    assert read_answer(path) == "{}"
