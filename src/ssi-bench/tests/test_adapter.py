import base64
import csv
import hashlib
import io
import json
import os
import runpy
import tomllib
from itertools import combinations, permutations

import pytest
from PIL import Image

from ssi_bench import adapter
from ssi_bench.adapter import SSIBenchAdapter, select, task_name, write_task

verifier = runpy.run_path(str(adapter.ROOT / "task-template/tests/grade.py"))
grade = verifier["grade"]
read_answer = verifier["read_answer"]


def jpeg(i):
    buf = io.BytesIO()
    Image.new("RGB", (10, 20), (i * 30, 0, 30)).save(buf, format="JPEG")
    return base64.b64encode(buf.getvalue()).decode("ascii")


def sample(i, slug):
    category, n = adapter.TASKS[slug]
    key = {
        "multi_view_geometric": "MV_RELATIVE_DISTANCE",
        "multi_view_topological": "MV_CYCLE_LENGTH",
    }.get(slug, slug.upper())
    count = 6 if slug.startswith("multi_view") else n + 1
    return {
        "index": str(i),
        "task": slug,
        "category": category,
        "question": key + "_PROMPT_TEMPLATE",
        "annotation_color": "magenta",
        "answer": json.dumps(list(range(n, 0, -1))),
        "image": json.dumps([jpeg(j) for j in range(count)]),
    }


@pytest.fixture()
def snapshot(monkeypatch, tmp_path):
    path = tmp_path / "SSI_Bench.tsv"
    source = [sample(0, slug) for slug in adapter.TASKS]
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(source[0]), delimiter="\t")
        writer.writeheader()
        for i in range(1000):
            writer.writerow({**source[i % 10], "index": i + 1})
    monkeypatch.setattr(
        adapter, "TSV_SHA256", hashlib.sha256(path.read_bytes()).hexdigest()
    )
    return tmp_path


@pytest.mark.parametrize("slug", list(adapter.TASKS))
def test_task(tmp_path, slug):
    row = sample(37, slug)
    target = tmp_path / "ssi-0037"
    write_task(row, target)
    config = tomllib.loads((target / "task.toml").read_text())
    assert config["task"]["name"] == "ssi-bench/ssi-0037"
    assert len(config["task"]["authors"]) == 13
    assert config["metadata"]["source_task"] == slug
    assert config["verifier"]["environment_mode"] == "separate"
    assert config["artifacts"] == ["/app/answer.txt"]
    assert config["agent"]["user"] == "agent"
    env = target / "environment"
    photos = json.loads(row["image"])
    assert int((env / "view_count.txt").read_text()) == len(photos)
    names = [f"view{i + 1}.jpg" for i in range(len(photos))]
    assert {p.name for p in env.iterdir()} == {
        "Dockerfile",
        "docker-compose.yaml",
        "question.txt",
        "view_count.txt",
        *names,
    }
    for filename, encoded in zip(names, photos, strict=True):
        assert (env / filename).read_bytes() == base64.b64decode(encoded)
    question = (env / "question.txt").read_text()
    assert question == adapter.ASSETS["prompts"][row["question"]].format(
        color="magenta"
    )
    assert question in (target / "instruction.md").read_text()
    assert (target / "tests/expected.txt").read_text().strip() == row["answer"]
    assert "'" + row["answer"] + "'" in (target / "solution/solve.sh").read_text()


def test_selection_and_overwrite(snapshot):
    out = snapshot / "out"
    converter = SSIBenchAdapter(
        out, source_dir=snapshot, task_ids=["37", "ssi-0001"], limit=1
    )
    assert converter.run() == 1
    assert [p.name for p in out.iterdir()] == ["ssi-0037"]
    with pytest.raises(FileExistsError):
        converter.run()
    converter.overwrite = True
    assert converter.run() == 1
    (out / "ssi-0037/task.toml").write_text('name = "keep"')
    with pytest.raises(FileExistsError):
        converter.run()
    for ids in [["37", "ssi-0037"], ["1200"], ["../37"]]:
        with pytest.raises(ValueError):
            SSIBenchAdapter(out, source_dir=snapshot, task_ids=ids).run()
    (snapshot / "SSI_Bench.tsv").write_text("broken")
    with pytest.raises(ValueError, match="checksum"):
        converter.run()


def test_proportional_selection():
    slugs = list(adapter.TASKS)
    index = {task_name(str(i)): slugs[i % 10] for i in range(1, 1001)}
    chosen = select(index, "parity")
    assert len(chosen) == 100
    assert chosen == select(dict(reversed(index.items())), "parity")
    assert all(sum(index[u] == k for u in chosen) == 10 for k in slugs)
    for i in range(10):
        index[task_name(str(i * 10 + 1))] = slugs[2]
    chosen = select(index, "parity")
    assert len(chosen) == 100
    assert sum(index[u] == slugs[1] for u in chosen) == 9
    assert sum(index[u] == slugs[2] for u in chosen) == 11


@pytest.mark.parametrize(
    "change",
    [
        {"answer": "[1, 2, 2]"},
        {"answer": "[true, 2, 3]"},
        {"answer": "[0, 1, 2]"},
        {"category": "topological"},
        {"image": "[]"},
        {"image": json.dumps(["bm90IGpwZw=="] * 4)},
    ],
)
def test_bad_source(tmp_path, change):
    with pytest.raises(ValueError):
        write_task({**sample(1, "area"), **change}, tmp_path / "broken")


@pytest.mark.parametrize(
    "text",
    [
        "",
        "[1,1,2]",
        "[0,1,2]",
        "[1.0,2,3]",
        "[True, 2, 3]",
        "[1,2]",
        "[[1,2,3]]",
        "[1,2,__import__('os')]",
        "[1,2,3",
        "[-1,2,3]",
        "(1,2,3)",
        "[1,2,3,4]",
    ],
)
def test_invalid_responses(text):
    assert grade(text, [1, 2, 3]) == (0, 0.0)


def test_last_valid_list_wins():
    assert grade("First [3,2,1], final [' 1',2,'3']. [2,2,2]", [1, 2, 3]) == (1, 1.0)
    assert grade("[1,2,3] followed by [2,1,3]", [1, 2, 3]) == (0, 2 / 3)


@pytest.mark.parametrize("n", [3, 4])
def test_all_permutations(n):
    for gold in permutations(range(1, n + 1)):
        for pred in permutations(range(1, n + 1)):
            pairs = set(combinations(pred, 2))
            metric = len(pairs.intersection(combinations(gold, 2))) / len(pairs)
            assert grade(str(list(pred)), list(gold)) == (int(pred == gold), metric)


def test_file_handling(tmp_path):
    path = tmp_path / "answer.txt"
    gold = tmp_path / "expected.txt"
    gold.write_text("[1,2,3]")
    assert read_answer(path) == ""
    assert read_answer(tmp_path) == ""
    path.symlink_to(gold)
    assert read_answer(path) == ""
    path.unlink()
    os.mkfifo(path)
    assert read_answer(path) == ""
    path.unlink()
    for data in (b"\xff", b" " * 65536 + b"[1,2,3]"):
        path.write_bytes(data)
        assert read_answer(path) == ""
    path.write_text("[1,2,3]")
    assert read_answer(path) == "[1,2,3]"
