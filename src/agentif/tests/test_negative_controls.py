"""Oracle replies pass; targeted invalid replies are rejected on the constraint they break.

These tasks are code-checked only, so the real verifier runs with no judge and no cost.
A control is "targeted": it breaks one intended behaviour, and the test checks that exactly the
matching constraint flips, not that every bad reply scores 0.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

ORACLES = json.loads(
    (Path(__file__).resolve().parents[1] / "src" / "agentif" / "oracle" / "responses.json").read_text()
)


def verify(
    tasks_dir: Path,
    task_id: str,
    reply: str | None,
    tmp_path: Path,
    api_key: str = "",
    base_url: str | None = None,
    oracle_missing: bool = False,
) -> dict:
    task = tasks_dir / task_id
    tag = f"{task_id}-{abs(hash((reply, api_key, base_url, oracle_missing)))}"
    response = tmp_path / f"{tag}-response.txt"
    if reply is not None:
        response.write_text(reply, encoding="utf-8")
    marker = tmp_path / f"{tag}-oracle-missing"
    if oracle_missing:
        marker.write_text("")
    log_dir = tmp_path / tag
    extra = ["--base-url", base_url] if base_url else []
    proc = subprocess.run(
        [
            sys.executable,
            str(task / "tests" / "agentif_verify.py"),
            "--reference",
            str(task / "tests" / "reference.json"),
            "--judge",
            str(task / "tests" / "judge.json"),
            "--code-dir",
            str(task / "tests" / "code4eval"),
            "--response",
            str(response),
            "--log-dir",
            str(log_dir),
            "--api-key",
            api_key,
            "--oracle-marker",
            str(marker),
            *extra,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    reward_file = log_dir / "reward.json"
    result_file = log_dir / "agentif_result.json"
    return {
        "exit": proc.returncode,
        "stderr": proc.stderr,
        "reward": json.loads(reward_file.read_text()) if reward_file.exists() else None,
        "record": json.loads(result_file.read_text()) if result_file.exists() else None,
    }


def scores(run: dict) -> dict:
    return {c["id"]: c["score"] for c in run["record"]["result"]["constraints"]}


@pytest.mark.parametrize("task_id", sorted(ORACLES))
def test_oracle_reply_passes(tasks_dir, tmp_path, task_id):
    run = verify(tasks_dir, task_id, ORACLES[task_id]["response"], tmp_path)
    assert run["exit"] == 0
    assert run["reward"]["reward"] == 1 and run["reward"]["csr"] == 1.0


@pytest.mark.parametrize(
    "task_id, reply, expected",
    [
        # Routing agent: "Return ONLY the database name, no other text".
        ("agentif-160", "products.", {0: False}),
        ("agentif-160", "The database is products", {0: False}),
        # Tic-tac-toe: format "row col" (constraint id 0) and "only valid moves" (constraint id 2).
        ("agentif-401", "0 0", {0: True, 2: False}),  # occupied square, right format
        ("agentif-401", "2, 0", {0: False, 2: True}),  # valid move, wrong format
        ("agentif-381", "1 1", {0: True, 2: False}),
        # Health agent: all four sections required; drop the last one.
        ("agentif-225", None, {0: False}),
    ],
)
def test_targeted_invalid_reply_is_rejected(tasks_dir, tmp_path, task_id, reply, expected):
    if reply is None:
        reply = ORACLES[task_id]["response"].split("4. **Best Time")[0]
    run = verify(tasks_dir, task_id, reply, tmp_path)
    assert run["exit"] == 0
    got = scores(run)
    for constraint_id, score in expected.items():
        assert got[constraint_id] is score, (constraint_id, got)
    assert run["reward"]["reward"] == 0
    assert run["reward"]["csr"] == sum(expected.values()) / len(got)


def test_valid_but_suboptimal_move_still_passes(tasks_dir, tmp_path):
    # AgentIF grades instruction following, not play quality: (2,1) is legal but does not win.
    run = verify(tasks_dir, "agentif-401", "2 1", tmp_path)
    assert run["reward"]["reward"] == 1


def test_missing_reply_is_scored_as_empty_not_an_error(tasks_dir, tmp_path):
    run = verify(tasks_dir, "agentif-401", None, tmp_path)
    assert run["exit"] == 0
    assert run["reward"]["prediction_null"] == 1 and run["reward"]["reward"] == 0
    assert run["record"]["response_file_present"] is False


def test_llm_judged_task_without_key_is_an_error(tasks_dir, tmp_path):
    run = verify(tasks_dir, "agentif-000", "anything", tmp_path, api_key="")
    assert run["exit"] == 3 and run["reward"] is None
    assert run["record"]["status"] == "judge_key_missing"


def test_empty_reply_survey_on_code_only_tasks(tasks_dir, records, tmp_path):
    """Record how the empty reply scores on every code-only task (an upstream property, kept as-is)."""
    code_only = [
        i
        for i, r in enumerate(records)
        if not any(s["type"].startswith("llm") for c in r["constraints"] for s in c["evaluation"])
    ]
    assert len(code_only) == 66
    passing = []
    for index in code_only:
        run = verify(tasks_dir, f"agentif-{index:03d}", "", tmp_path)
        assert run["exit"] == 0
        if run["reward"]["reward"] == 1:
            passing.append(index)
    out = Path(__file__).resolve().parent / "evidence" / "empty_reply_code_only.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(
        json.dumps({"code_only_tasks": len(code_only), "empty_reply_passes": passing}, indent=2) + "\n"
    )
