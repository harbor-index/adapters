"""Generation: output layout, stale-directory guard, verifier behaviour."""

import json
import subprocess
import sys
import tomllib

import pytest

from medxpertqa_mm.adapter import MedXpertQAMMAdapter

JPEG = b"\xff\xd8\xff\xd9"


@pytest.fixture
def source_dir(tmp_path):
    source = tmp_path / "source"
    (source / "MM").mkdir(parents=True)
    (source / "images").mkdir()
    rows = []
    for n, label in enumerate("ACEBD"):
        images = [f"MM-{n}-a.jpeg", f"MM-{n}-b.jpeg"][: 1 + n % 2]
        for name in images:
            (source / "images" / name).write_bytes(JPEG)
        rows.append(
            {
                "id": f"MM-{n}",
                "question": f'Question {n} with "quotes" and {{braces}}?\nAnswer Choices: (A) a (B) b (C) c (D) d (E) e',
                "options": {letter: letter.lower() for letter in "ABCDE"},
                "label": label,
                "images": images,
                "medical_task": "Diagnosis",
                "body_system": "Other / NA",
                "question_type": "Reasoning",
            }
        )
    (source / "MM" / "test.jsonl").write_text("\n".join(map(json.dumps, rows)) + "\n")
    return source


def _generate(source_dir, output_dir, **kwargs):
    return MedXpertQAMMAdapter(output_dir, source_dir=source_dir, **kwargs).run()


def test_task_layout_and_isolation_settings(source_dir, tmp_path):
    out = tmp_path / "out"
    assert len(_generate(source_dir, out)) == 5
    task = out / "mm-1"
    config = tomllib.loads((task / "task.toml").read_text())
    assert config["task"]["name"] == "tsinghuac3i/medxpertqa-mm__mm-1"
    assert config["artifacts"] == ["/app/answer.txt"]
    assert config["verifier"]["environment_mode"] == "separate"
    assert config["verifier"]["network_mode"] == "no-network"
    assert config["agent"]["network_mode"] == "no-network"
    assert sorted(p.name for p in (task / "environment" / "images").iterdir()) == [
        "MM-1-a.jpeg",
        "MM-1-b.jpeg",
    ]
    # the label exists only under tests/ and in the oracle
    label = json.loads((task / "tests" / "ground_truth.json").read_text())["label"]
    assert label == ["C"]
    assert not list((task / "environment").rglob("ground_truth*"))
    assert 'echo "C"' in (task / "solution" / "solve.sh").read_text()


def test_refuses_to_mix_with_leftover_tasks(source_dir, tmp_path):
    out = tmp_path / "out"
    _generate(source_dir, out)
    with pytest.raises(RuntimeError, match="not part of this selection"):
        _generate(source_dir, out, limit=2, overwrite=True)
    # regenerating named tasks in place stays possible
    assert len(_generate(source_dir, out, task_ids=["MM-3"], overwrite=True)) == 1
    # and a fresh directory works
    assert len(_generate(source_dir, tmp_path / "fresh", limit=2)) == 2


def _score(task, tmp_path, answer, stale_reward=None):
    work = tmp_path / "run"
    (work / "app").mkdir(parents=True, exist_ok=True)
    (work / "logs" / "verifier").mkdir(parents=True, exist_ok=True)
    reward = work / "logs" / "verifier" / "reward.txt"
    if stale_reward is not None:
        reward.write_text(stale_reward)
    if answer is not None:
        (work / "app" / "answer.txt").write_text(answer)
    script = (task / "tests" / "test.sh").read_text()
    script = script.replace("python3 ", f"{sys.executable} ")
    for inside, outside in (
        ("/app/", f"{work}/app/"),
        ("/tests/", f"{task}/tests/"),
        ("/logs/verifier", f"{work}/logs/verifier"),
    ):
        script = script.replace(inside, outside)
    subprocess.run(["bash", "-c", script], check=True, capture_output=True)
    return reward.read_text().strip()


@pytest.mark.parametrize(
    "answer, expected",
    [
        ("A", "1"),
        ("Therefore, among A through E, the answer is (A).", "1"),
        ("The answer is A, because B is unlikely.", "1"),
        ("B", "0"),
        ("a", "0"),  # upstream's pattern only matches capital letters
        ("", "0"),
        ("No answer provided: content_filter.", "0"),
        (None, "0"),  # no answer file
    ],
)
def test_verifier_scores_like_upstream(source_dir, tmp_path, answer, expected):
    out = tmp_path / "out"
    _generate(source_dir, out, task_ids=["MM-0"])  # label A
    assert _score(out / "mm-0", tmp_path, answer) == expected


def test_verifier_ignores_a_reward_file_left_by_the_agent(source_dir, tmp_path):
    out = tmp_path / "out"
    _generate(source_dir, out, task_ids=["MM-0"])
    assert _score(out / "mm-0", tmp_path, "B", stale_reward="1\n") == "0"
