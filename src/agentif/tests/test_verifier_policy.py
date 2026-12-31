"""Verifier policies around upstream scoring: conditional judge replies, missing oracles versus
legitimate empty replies, and how long a stalled judge can hold a call (local mocks only)."""

from __future__ import annotations

import copy
import importlib.util
import sys
import time
from pathlib import Path

import pytest
from mock_openai import MockOpenAI
from test_negative_controls import verify

from agentif.adapter import UPSTREAM_DIR, task_id_for

VERIFY_SCRIPT = (
    Path(__file__).resolve().parents[1] / "src" / "agentif" / "task-template" / "tests" / "agentif_verify.py"
)


def load(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def conditional_task(records) -> int:
    """The smallest task with a conditional judge step followed by another LLM step."""

    def ok(r):
        return any(
            [s["type"] for s in c["evaluation"]][:2] == ["llm_conditional_check", "llm"]
            for c in r["constraints"]
        )

    return min((len(r["constraints"]), i) for i, r in enumerate(records) if ok(r))[1]


def scripted_judge(record: dict, condition_reply):
    """condition_reply for conditional prompts, "YES" for every other judge prompt."""
    prefixes = [
        s["exec"].split("{response}")[0]
        for c in record["constraints"]
        for s in c["evaluation"]
        if s["type"] == "llm_conditional_check"
    ]
    return lambda prompt: condition_reply if any(p and prompt.startswith(p) for p in prefixes) else "YES"


def upstream_result(record: dict, reply: str, base_url: str, tmp_path: Path) -> dict:
    """What upstream process_item itself returns for this reply (no adapter code involved)."""
    sys.path.insert(0, str(UPSTREAM_DIR / "code4eval"))
    upstream = load(UPSTREAM_DIR / "code4eval" / "1.evaluation_api.py", f"up_{time.time_ns()}")
    verifier = load(VERIFY_SCRIPT, f"ver_{time.time_ns()}")
    upstream.args = verifier.judge_args(
        {"backbone": "gpt-5.6-luna", "temperature": 1.0, "max_tokens": 8192, "reasoning_effort": "medium"},
        "mock-key",
        base_url,
        tmp_path / f"cache-{time.time_ns()}.pkl",
    )
    vert = copy.deepcopy(record)
    vert["output"] = {"content": reply}
    return upstream.process_item(vert)


@pytest.mark.parametrize(
    "condition_reply, reply_class, status",
    [
        ("YES", "yes", "scored"),
        ("NO", "no", "scored"),
        ("", "empty", "scored"),  # upstream: condition_not_met
        ("MAYBE", "other", "scored"),  # upstream: condition_not_met
        (None, "none", "judge_error"),  # upstream: judge_null, an error here
    ],
)
def test_conditional_replies_are_classified_not_rescored(
    tasks_dir, records, tmp_path, condition_reply, reply_class, status
):
    index = conditional_task(records)
    task_id = task_id_for(index)
    reply = "some reply"
    with MockOpenAI(scripted_judge(records[index], condition_reply)) as judge:
        run = verify(tasks_dir, task_id, reply, tmp_path, api_key="mock-key", base_url=judge.base_url)
        expected = upstream_result(records[index], reply, judge.base_url, tmp_path)
    record = run["record"]
    assert record["status"] == status
    counts = record["condition_replies"]["counts"]
    n_conditional = sum(
        s["type"] == "llm_conditional_check" for c in records[index]["constraints"] for s in c["evaluation"]
    )
    assert counts[reply_class] == n_conditional and sum(counts.values()) == n_conditional
    ambiguous = record["condition_replies"]["ambiguous"]
    assert (len(ambiguous) > 0) == (reply_class in ("empty", "other"))
    assert all(a["constraint_id"] is not None for a in record["condition_replies"]["calls"])
    # Scores and exclusion reasons are exactly upstream's.
    ours = [(c.get("score"), c.get("null_reason")) for c in record["result"]["constraints"]]
    theirs = [(c.get("score"), c.get("null_reason")) for c in expected["constraints"]]
    assert ours == theirs
    if reply_class in ("no", "empty", "other"):
        conditional_ids = {a["constraint_index"] for a in record["condition_replies"]["calls"]}
        for j in conditional_ids:
            assert record["result"]["constraints"][j]["null_reason"] == "condition_not_met"


@pytest.mark.parametrize(
    "reply, score",
    [
        ("<execute_command><requires_approval>YES</requires_approval></execute_command>", True),
        ("NOTE: running the command now", False),  # "NO" in "NOTE": a false fail, as upstream
        ("running the command now", None),  # no YES/NO in the reply: judge_unparsed, excluded
    ],
)
def test_condition_only_quirk_is_kept_and_not_an_error(tasks_dir, records, tmp_path, reply, score):
    index = 520
    (constraint,) = [
        c
        for c in records[index]["constraints"]
        if [s["type"] for s in c["evaluation"]] == ["llm_conditional_check"]
    ]
    with MockOpenAI(scripted_judge(records[index], "YES")) as judge:
        run = verify(
            tasks_dir, task_id_for(index), reply, tmp_path, api_key="mock-key", base_url=judge.base_url
        )
    record = run["record"]
    assert record["status"] == "scored"
    (scored,) = [c for c in record["result"]["constraints"] if c["id"] == constraint["id"]]
    assert scored["score"] is score
    if score is None:
        assert scored["null_reason"] == "judge_unparsed"
        assert run["reward"] is not None and record["rewards"]["condition_only_unparsed_constraints"] == 1


def test_missing_oracle_never_passes_but_empty_reply_still_does(tasks_dir, tmp_path):
    """agentif-168 accepts the empty reply (upstream routing rule). An agent's empty or missing
    reply still scores 1; a missing oracle is refused."""
    for reply in ("", None):
        run = verify(tasks_dir, "agentif-168", reply, tmp_path)
        assert run["exit"] == 0 and run["reward"]["reward"] == 1 and run["reward"]["prediction_null"] == 1
    refused = verify(tasks_dir, "agentif-168", None, tmp_path, oracle_missing=True)
    assert refused["exit"] == 3 and refused["reward"] is None
    assert refused["record"]["status"] == "oracle_missing"
    # The refusal comes before any judge or key handling, on judged tasks too.
    judged = verify(tasks_dir, "agentif-000", None, tmp_path, oracle_missing=True)
    assert judged["record"]["status"] == "oracle_missing"


def test_a_stalled_judge_attempt_is_three_sdk_requests(tmp_path, monkeypatch):
    """Upstream's judge client with a short request timeout against a judge that never answers in
    time: each upstream attempt is 3 HTTP requests (the SDK's 2 retries), 10 attempts in all, and
    upstream sleeps 3 + 6 + ... + 27 = 135 s between them. This is why the verifier budget is
    120 + 60 x steps + 3 x 600 + 135 s and why a full outage fails closed instead."""
    sys.path.insert(0, str(UPSTREAM_DIR / "code4eval"))
    model_mod = load(UPSTREAM_DIR / "code4eval" / "model.py", f"model_{time.time_ns()}")
    cache_mod = load(UPSTREAM_DIR / "code4eval" / "cache.py", f"cache_{time.time_ns()}")
    sleeps = []
    # Replace only model.py's view of `time` (the mock server and the SDK keep the real one).
    monkeypatch.setattr(model_mod, "time", type("FakeTime", (), {"sleep": staticmethod(sleeps.append)}))
    with MockOpenAI("stall:2") as judge:
        client = model_mod.APIModel(
            cache_mod.Cache(str(tmp_path / "c.pkl")),
            judge.base_url,
            "gpt-5.6-luna",
            "k",
            reasoning_effort="medium",
            timeout=0.2,
        )
        started = time.monotonic()
        assert client.generate("Is this a test? Answer YES or NO.", temperature=1.0) is None
        elapsed = time.monotonic() - started
        n_requests = len(judge.requests)
    assert n_requests == 30  # 10 upstream attempts x 3 SDK requests
    assert sleeps == [3 * k for k in range(1, 10)] and sum(sleeps) == 135
    assert client.last_error and "timed out" in client.last_error.lower()
    assert elapsed < 60  # SDK back-off between its own retries is short (0.5-8 s)
