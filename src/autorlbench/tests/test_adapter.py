import filecmp
import json
import os
import shutil
import subprocess
import sys
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest

from autorlbench import upstream
from autorlbench.adapter import TASK_NAMES, AutorlbenchAdapter


@pytest.fixture(scope="session")
def original():
    return upstream.load()


@pytest.fixture(scope="session")
def dataset(tmp_path_factory):
    output_dir = tmp_path_factory.mktemp("dataset")
    AutorlbenchAdapter(output_dir=output_dir).run()
    return output_dir


def generated(dataset):
    for name in TASK_NAMES:
        yield name, dataset / AutorlbenchAdapter.task_id(name)


def assert_same_tree(left: Path, right: Path) -> None:
    comparison = filecmp.dircmp(left, right, ignore=[], hide=[])
    assert not comparison.left_only and not comparison.right_only, (left, right)
    _, mismatch, errors = filecmp.cmpfiles(
        left, right, comparison.common_files, shallow=False
    )
    assert not mismatch and not errors, (left, mismatch, errors)
    for name in comparison.common_dirs:
        assert_same_tree(left / name, right / name)


def test_one_task_per_original_task(dataset, original):
    assert len(TASK_NAMES) == len(original.tasks) == 30
    assert sorted(p.name for p in dataset.iterdir()) == [
        f"issue-{number:02d}" for number in range(1, 31)
    ]


def test_task_config(dataset, original):
    for name, task_dir in generated(dataset):
        config = tomllib.loads((task_dir / "task.toml").read_text())
        assert config["task"]["name"] == f"autorlbench/{task_dir.name}"
        assert config["task"]["authors"] == [{"name": original.tasks[name].author}]
        assert config["artifacts"] == ["/logs/artifacts"]
        assert config["agent"]["network_mode"] == "no-network"
        assert config["verifier"]["environment_mode"] == "separate"
        env = config["environment"]["env"]
        assert original.tasks[name].env.items() <= env.items()
        assert original.offline_env.keys() <= env.keys()


def test_original_inputs_are_unmodified(dataset, original):
    for name, task_dir in generated(dataset):
        task = original.tasks[name]
        instruction = (task_dir / "instruction.md").read_text(encoding="utf-8")
        expected = (task.issue_dir / "instruction.md").read_text(encoding="utf-8")
        assert instruction.rstrip("\n") == expected.rstrip("\n")
        assert_same_tree(task.root / "workspace", task_dir / "environment/workspace")
        for relative, copy in (
            ("evaluations/issue/oracle.md", "solution/oracle.md"),
            ("evaluations/issue/ground_truth.json", "tests/ground_truth.json"),
        ):
            assert (task.root / relative).read_bytes() == (task_dir / copy).read_bytes()
        for source in (original.root / upstream.GRADER_DIR).glob("*.py"):
            copy = task_dir / "tests/issue_eval" / source.name
            assert source.read_bytes() == copy.read_bytes()


def test_private_prepare_inputs_are_staged(dataset, original):
    staged = []
    for name, task_dir in generated(dataset):
        private = original.tasks[name].issue_dir / "verifier/prepare"
        copy = task_dir / "environment/prepare/private"
        assert private.is_dir() == copy.is_dir()
        if private.is_dir():
            assert_same_tree(private, copy)
            staged.append(name)
    assert staged == [
        "skyrl_sql_actor_objective",
        "verl_grpo_catalog_lookup",
        "verl_taco_wrong_expected_output",
    ]


def test_no_unrendered_placeholder_or_original_name(dataset):
    for _, task_dir in generated(dataset):
        for relative in (
            "task.toml",
            "instruction.md",
            "environment/Dockerfile",
            "environment/activate.sh",
            "solution/solve.sh",
            "tests/test.sh",
        ):
            text = (task_dir / relative).read_text(encoding="utf-8")
            for placeholder in (
                "{task_id}",
                "{image}",
                "{answer_path}",
                "{results_dir}",
                "{agent_env}",
            ):
                assert placeholder not in text
            for name in TASK_NAMES:
                assert name not in text


def test_selection_and_overwrite(tmp_path):
    options = {"output_dir": tmp_path, "task_ids": ["issue-03", TASK_NAMES[0]]}
    assert AutorlbenchAdapter(**options).run() == ["issue-01", "issue-03"]
    marker = tmp_path / "issue-03" / "marker"
    marker.touch()
    AutorlbenchAdapter(**options).run()
    assert marker.exists()
    AutorlbenchAdapter(**options, overwrite=True).run()
    assert not marker.exists()
    assert AutorlbenchAdapter(output_dir=tmp_path / "two", limit=2).run() == [
        "issue-01",
        "issue-02",
    ]
    with pytest.raises(ValueError, match="nope"):
        AutorlbenchAdapter(output_dir=tmp_path, task_ids=["nope"]).run()


def test_failed_generation_leaves_no_partial_task(tmp_path, original):
    name = TASK_NAMES[2]
    intact = original.tasks[name]
    incomplete = tmp_path / "original" / name
    shutil.copytree(intact.root, incomplete, symlinks=True)
    (incomplete / "evaluations/issue/ground_truth.json").unlink()
    output_dir = tmp_path / "out"
    options = {"output_dir": output_dir, "task_ids": [name]}

    adapter = AutorlbenchAdapter(**options)
    adapter.upstream.tasks[name] = replace(intact, root=incomplete)
    with pytest.raises(FileNotFoundError, match="ground_truth.json"):
        adapter.run()
    assert list(output_dir.iterdir()) == []

    AutorlbenchAdapter(**options).run()
    assert (output_dir / "issue-03/tests/ground_truth.json").is_file()

    adapter.overwrite = True
    with pytest.raises(FileNotFoundError, match="ground_truth.json"):
        adapter.run()
    assert [path.name for path in output_dir.iterdir()] == ["issue-03"]
    assert (output_dir / "issue-03/tests/ground_truth.json").is_file()


def grade(dataset, answer: Path, output_dir: Path, **env):
    output_dir.mkdir()
    return subprocess.run(
        [
            sys.executable,
            "-I",
            str(dataset / "issue-03/tests/grade.py"),
            "--answer",
            str(answer),
            "--reward",
            str(output_dir / "reward.txt"),
        ],
        env={**os.environ, "AUTORLBENCH_RUN_ID": "issue-03", **env},
        check=False,
        capture_output=True,
        text=True,
    )


def test_answers_that_need_no_judge_score_zero(dataset, tmp_path):
    secret = tmp_path / "elsewhere.md"
    secret.write_text("VERDICT: unhealthy")
    link = tmp_path / "link.md"
    link.symlink_to(secret)
    binary = tmp_path / "binary.md"
    binary.write_bytes(b"\xff\xfe\x00")
    folder = tmp_path / "folder.md"
    folder.mkdir()
    large = tmp_path / "large.md"
    large.write_text("a" * (1024 * 1024 + 1))
    cases = {
        "missing": (tmp_path / "missing.md", "no_submitted_answer"),
        "link": (link, "unreadable_answer"),
        "binary": (binary, "unreadable_answer"),
        "folder": (folder, "unreadable_answer"),
        "large": (large, "unreadable_answer"),
    }
    for label, (answer, status) in cases.items():
        output_dir = tmp_path / f"out-{label}"
        result = grade(dataset, answer, output_dir)
        assert result.returncode == 0, result.stderr
        assert float((output_dir / "reward.txt").read_text()) == 0.0
        report = json.loads((output_dir / "result.json").read_text())
        assert report["metrics"]["status"] == status
        assert report["metrics"]["strict_pass"] == 0
        assert report["metrics"]["tiered_score"] == 0.0


def test_judge_failure_writes_no_reward(dataset, tmp_path):
    result = grade(
        dataset,
        dataset / "issue-03/solution/oracle.md",
        tmp_path / "out",
        OPENAI_BASE_URL="http://127.0.0.1:9/v1",
        OPENAI_API_KEY="unused",
        AUTORLBENCH_JUDGE_MODEL="gpt-5.6-terra",
        AUTORLBENCH_ISSUE_VOTES="1",
        AUTORLBENCH_JUDGE_TIMEOUT_S="5",
    )
    assert result.returncode != 0
    assert not (tmp_path / "out/reward.txt").exists()


def test_download_mirrors(tmp_path, dataset):
    def arguments(task_dir):
        lines = (task_dir / "environment/Dockerfile").read_text().splitlines()
        return [line for line in lines if line.startswith("ARG ")]

    AutorlbenchAdapter(
        output_dir=tmp_path,
        limit=1,
        hf_endpoint="https://hf.example",
        pip_index_url="https://pypi.example/simple",
    ).run()
    assert arguments(tmp_path / "issue-01") == [
        "ARG HF_ENDPOINT=https://hf.example",
        "ARG AUTORLBENCH_PIP_INDEX_URL=https://pypi.example/simple",
    ]
    assert arguments(dataset / "issue-01") == [
        "ARG HF_ENDPOINT=https://huggingface.co",
        "ARG AUTORLBENCH_PIP_INDEX_URL=",
    ]
