"""Regression tests for the P-Bench task template and verifier.

Run from the adapter directory: uv run --with pytest pytest tests -q
"""

import json
import os
import re
import subprocess
import sys
import tomllib
from pathlib import Path

import pytest

from p_bench.adapter import TEMPLATE_DIR, PBenchAdapter, load_parity_task_ids, select_parity_subset

GRADER = TEMPLATE_DIR / "tests" / "grade_pbench.py"
GOLD = {"p_value": 0.03, "decision": "reject"}


def grade(tmp_path: Path, answer=None, *, raw_text=None, setup=None, gold=GOLD):
    """Run the shipped grader on host paths; return (exit code, reward, metrics)."""
    answer_path = tmp_path / "answer.json"
    key_path = tmp_path / "answer_key.json"
    key_path.write_text(json.dumps(gold))
    if raw_text is not None:
        answer_path.write_text(raw_text)
    elif answer is not None:
        answer_path.write_text(json.dumps(answer))
    if setup:
        setup(answer_path, key_path)
    env = {
        "PATH": os.environ.get("PATH", ""),
        "PBENCH_ANSWER_PATH": str(answer_path),
        "PBENCH_ANSWER_KEY_PATH": str(key_path),
        "PBENCH_REWARD_PATH": str(tmp_path / "reward.txt"),
        "PBENCH_METRICS_PATH": str(tmp_path / "metrics.json"),
    }
    proc = subprocess.run(
        [sys.executable, str(GRADER)], env=env, capture_output=True, text=True, timeout=30
    )
    reward_path = tmp_path / "reward.txt"
    reward = reward_path.read_text().strip() if reward_path.exists() else None
    metrics_path = tmp_path / "metrics.json"
    metrics = json.loads(metrics_path.read_text()) if metrics_path.exists() else None
    return proc.returncode, reward, metrics


def test_instruction_example_is_valid_json():
    text = PBenchAdapter(output_dir=Path("unused"))._render(
        TEMPLATE_DIR / "instruction.md", question="Q?", r_version="4.4.3"
    )
    blocks = re.findall(r"```json\n(.*?)```", text, re.DOTALL)
    assert len(blocks) == 1
    assert set(json.loads(blocks[0])) == {"p_value", "decision"}


def test_example_answer_from_instruction_scores(tmp_path):
    text = PBenchAdapter(output_dir=Path("unused"))._render(
        TEMPLATE_DIR / "instruction.md", question="Q?", r_version="4.4.3"
    )
    example = re.search(r"```json\n(.*?)```", text, re.DOTALL).group(1)
    gold = json.loads(example)
    assert grade(tmp_path, raw_text=example, gold=gold)[:2] == (0, "1")


def test_correct_answer_scores_one(tmp_path):
    rc, reward, metrics = grade(tmp_path, GOLD)
    assert (rc, reward, metrics["raw"], metrics["strict"]) == (0, "1", True, True)


def test_numeric_string_p_value_is_accepted(tmp_path):
    assert grade(tmp_path, {"p_value": "0.03", "decision": "reject"})[:2] == (0, "1")


@pytest.mark.parametrize("raw_text", ["[]", "null", '"reject"', "3", "{not json", ""])
def test_non_object_or_malformed_answer_scores_zero(tmp_path, raw_text):
    rc, reward, metrics = grade(tmp_path, raw_text=raw_text)
    assert (rc, reward, metrics["raw"]) == (0, "0", False)
    assert metrics["error"]


@pytest.mark.parametrize("p_value", [False, True, "< 0.05", [0.03], {"p": 0.03}, 1.5, -0.1])
def test_invalid_p_value_never_scores(tmp_path, p_value):
    rc, reward, metrics = grade(tmp_path, {"p_value": p_value, "decision": "reject"})
    assert (rc, reward, metrics["strict"]) == (0, "0", False)
    assert metrics["error"]


def test_boolean_false_is_not_p_zero(tmp_path):
    # float(False) == 0.0 would match a near-zero gold p-value.
    gold = {"p_value": 1e-30, "decision": "reject"}
    rc, reward, metrics = grade(tmp_path, {"p_value": False, "decision": "reject"}, gold=gold)
    assert (rc, reward) == (0, "0")


@pytest.mark.parametrize("decision", [None, "REJECT", ["reject"], 1])
def test_invalid_decision_scores_zero(tmp_path, decision):
    rc, reward, metrics = grade(tmp_path, {"p_value": 0.03, "decision": decision})
    assert (rc, reward, metrics["raw"]) == (0, "0", False)


def test_missing_answer_scores_zero(tmp_path):
    rc, reward, metrics = grade(tmp_path)
    assert (rc, reward) == (0, "0")
    assert "not found" in metrics["error"]


def test_symlink_to_gold_key_scores_zero(tmp_path):
    def link(answer, key):
        answer.symlink_to(key)

    rc, reward, metrics = grade(tmp_path, setup=link)
    assert (rc, reward, metrics["raw"]) == (0, "0", False)


def test_hard_link_to_gold_key_scores_zero(tmp_path):
    def link(answer, key):
        os.link(key, answer)

    rc, reward, metrics = grade(tmp_path, setup=link)
    assert (rc, reward, metrics["raw"]) == (0, "0", False)


def test_fifo_answer_does_not_hang(tmp_path):
    def fifo(answer, key):
        os.mkfifo(answer)

    rc, reward, metrics = grade(tmp_path, setup=fifo)
    assert (rc, reward) == (0, "0")


def test_bad_gold_key_is_a_verifier_error(tmp_path):
    def corrupt(answer, key):
        key.write_text("not json")

    rc, reward, _ = grade(tmp_path, GOLD, setup=corrupt)
    assert rc != 0 and reward is None


def test_symlinked_gold_key_is_a_verifier_error(tmp_path):
    def relink(answer, key):
        real = key.with_name("real_key.json")
        key.rename(real)
        key.symlink_to(real)

    rc, reward, _ = grade(tmp_path, GOLD, setup=relink)
    assert rc != 0 and reward is None


def test_frozen_parity_ids():
    ids = load_parity_task_ids()
    assert len(ids) == len(set(ids)) == 22


def test_frozen_parity_ids_match_seeded_derivation():
    try:
        manifest = PBenchAdapter(output_dir=Path("unused"))._load_manifest()
    except Exception as exc:  # offline
        pytest.skip(f"pinned P-Bench manifest unavailable: {exc}")
    ids = load_parity_task_ids()
    assert sorted(select_parity_subset(manifest)) == sorted(ids)
    assert set(manifest.set_index("task_id").loc[ids, "difficulty"]) == {"Hard"}


def test_task_isolation_settings():
    # Grading runs in a separate container that receives only answer.json;
    # neither phase has internet (the public manifest holds every answer).
    config = tomllib.loads((TEMPLATE_DIR / "task.toml").read_text())
    assert config["artifacts"] == ["/workspace/answer.json"]
    assert config["verifier"]["environment_mode"] == "separate"
    assert config["verifier"]["network_mode"] == "no-network"
    assert config["agent"]["network_mode"] == "no-network"
