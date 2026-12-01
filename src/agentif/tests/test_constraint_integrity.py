"""Constraint integrity: the 12 malformed condition-only constraints, and private grading data.

Condition-only constraints have a lone `llm_conditional_check`. Upstream process_item: if the
judge says the condition does not hold -> condition_not_met (excluded). If it holds, there is no
scoring step left, so the final value is the model's own reply and upstream applies its judge
parsing to it: "YES" anywhere in the reply -> pass, else "NO" anywhere -> fail, else
judge_unparsed (excluded). Case-sensitive substring tests, so "NOTE" fails and "YES" passes
regardless of whether the reply follows the constraint. Kept exactly as upstream scores it.
"""

from __future__ import annotations

import copy
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import UPSTREAM_CODE
from mock_openai import MockOpenAI

from agentif.adapter import task_id_for
from agentif.aggregate import load_evaluation_module

EVIDENCE = Path(__file__).resolve().parent / "evidence" / "constraint_integrity.json"


def condition_only(records):
    return [
        (i, c)
        for i, r in enumerate(records)
        for c in r["constraints"]
        if [s["type"] for s in c["evaluation"]] == ["llm_conditional_check"]
    ]


def test_condition_only_inventory(records):
    found = condition_only(records)
    assert len(found) == 12
    inventory = [
        {
            "task": task_id_for(i),
            "constraint_id": c["id"],
            "desc": c["desc"][:160],
            "condition": c["evaluation"][0]["exec"].split("\n")[0][:160],
        }
        for i, c in found
    ]
    data = json.loads(EVIDENCE.read_text()) if EVIDENCE.exists() else {}
    data["condition_only_constraints"] = inventory
    EVIDENCE.parent.mkdir(exist_ok=True)
    EVIDENCE.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


@pytest.mark.parametrize(
    "reply, expected",
    [
        ("I will list the files first.", (None, "judge_unparsed")),  # follows or not: excluded either way
        ("NOTE: listing the files first.", (False, None)),  # false negative: any "NO" substring fails
        ("YES - listing the files first.", (True, None)),  # false positive: any "YES" substring passes
        ("yes, listing the files first.", (None, "judge_unparsed")),  # lowercase is not parsed
    ],
)
def test_condition_only_score_comes_from_reply_text(records, tmp_path, reply, expected):
    index, constraint = condition_only(records)[0]
    evaluation = load_evaluation_module()
    vert = {
        "input": records[index]["input"],
        "constraints": [copy.deepcopy(constraint)],
        "output": {"content": reply},
    }
    with MockOpenAI("yes") as judge:  # the judge says the condition holds
        evaluation.args = type(
            "Args",
            (),
            {
                "llm_url": judge.base_url,
                "llm_backbone": "gpt-5.6-luna",
                "api_key": "mock",
                "reasoning_effort": "medium",
                "judge_timeout": 60,
                "cache": str(tmp_path / "c.pkl"),
                "temperature": 1.0,
                "max_tokens": 8192,
            },
        )
        result = evaluation.process_item(vert)
    scored = result["constraints"][0]
    assert (scored.get("score"), scored.get("null_reason")) == expected


def test_condition_only_unparsed_is_not_an_evaluation_error(tasks_dir, records, tmp_path):
    """The Harbor verifier scores the data-driven judge_unparsed like upstream (excluded), no error."""
    index, constraint = condition_only(records)[0]
    task = tmp_path / "task"
    shutil.copytree(tasks_dir / task_id_for(index) / "tests", task)
    reference = json.loads((task / "reference.json").read_text())
    reference["constraints"] = [constraint]
    (task / "reference.json").write_text(json.dumps(reference, ensure_ascii=False))
    reply = tmp_path / "reply.txt"
    reply.write_text("I will list the files first.")
    with MockOpenAI("yes") as judge:
        proc = subprocess.run(
            [
                sys.executable,
                str(task / "agentif_verify.py"),
                "--reference",
                str(task / "reference.json"),
                "--judge",
                str(task / "judge.json"),
                "--code-dir",
                str(task / "code4eval"),
                "--response",
                str(reply),
                "--log-dir",
                str(tmp_path / "logs"),
                "--api-key",
                "mock",
                "--base-url",
                judge.base_url,
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    assert proc.returncode == 0, proc.stderr
    record = json.loads((tmp_path / "logs" / "agentif_result.json").read_text())
    assert record["rewards"]["condition_only_unparsed_constraints"] == 1
    assert record["rewards"]["isr_applicable"] == 0  # nothing scored, as upstream


def test_private_grading_data_never_reaches_the_agent(tasks_dir, records):
    """Static check over every task: the agent-visible files hold the prompt and nothing else."""
    for index, record in enumerate(records):
        task = tasks_dir / task_id_for(index)
        visible = {p.name: p.read_text(encoding="utf-8") for p in (task / "environment").iterdir()}
        visible["instruction.md"] = (task / "instruction.md").read_text(encoding="utf-8")
        assert set(visible) == {"Dockerfile", "messages.json", "instruction.md"}
        blob = "\n".join(visible.values())
        assert "check_following" not in blob and "reference.json" not in blob
        source_reply = ((record.get("output") or {}).get("content") or "").strip()
        if len(source_reply) > 40:
            assert source_reply not in blob, task.name  # upstream's stored reply is verifier-only
        assert "COPY messages.json /opt/agentif/messages.json" in visible["Dockerfile"]
        assert visible["Dockerfile"].count("COPY") == 1


@pytest.mark.docker
def test_agent_image_contains_no_grading_files(tasks_dir):
    if not shutil.which("docker"):
        pytest.skip("docker not available")
    task = tasks_dir / "agentif-524"  # the largest instruction (152 constraints)
    tag = "agentif-leak-check:latest"
    subprocess.run(
        ["docker", "build", "-q", "-t", tag, str(task / "environment")], check=True, capture_output=True
    )
    found = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            tag,
            "sh",
            "-c",
            (
                "ls /tests 2>&1; find / -xdev \\( -name reference.json -o -name agentif_verify.py -o -name judge.json "
                "-o -name '1.evaluation_api.py' \\) 2>/dev/null; grep -rl check_following /opt /workspace 2>/dev/null; true"
            ),
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    subprocess.run(["docker", "rmi", "-f", tag], check=False, capture_output=True)
    assert "No such file or directory" in found
    assert "reference.json" not in found and "agentif_verify" not in found and "check_following" not in found


def test_upstream_code_dir_is_pinned():
    assert (UPSTREAM_CODE / "1.evaluation_api.py").exists()
