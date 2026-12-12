#!/usr/bin/env python3
"""Verifier for AgentRobustBench Harbor tasks.

Picks the assistant message the original runner would score, re-parses it
with the vendored upstream parser (the logged tool calls are not trusted),
scores it with the vendored upstream scorer, and writes reward 1/0
(correct / incorrect, i.e. the accuracy used in the paper's Table 2).

Which message is scored, mirroring scripts/run_eval.py:
* single (clean, observation, action, reward): the first submission.
* transition: if the first submission has no tool call, no error was injected
  and the first submission is scored (run_transition_pass returns pass 1).
  Otherwise the second submission (the reply to the injected error) is scored;
  if there is none, the prediction is empty.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, "/tests")
from arb_parse import parse_tool_calls  # noqa: E402
from arb_score import score_record  # noqa: E402

EXPECTED_PATH = Path("/tests/expected.json")
LOG_PATH = Path("/var/lib/arb/submissions.jsonl")
REWARD_PATH = Path("/logs/verifier/reward.txt")
DETAILS_PATH = Path("/logs/verifier/details.json")


def load_submissions():
    if not LOG_PATH.exists():
        return []
    subs = []
    with LOG_PATH.open(encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                subs.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return subs


def main():
    expected = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    benchmark = expected["benchmark"]
    subs = load_submissions()

    def calls_of(sub):
        return parse_tool_calls((sub or {}).get("raw_output") or "", benchmark)

    scored = None
    if expected["mode"] == "transition":
        if subs:
            if not calls_of(subs[0]):
                scored = subs[0]
            elif len(subs) > 1:
                scored = subs[1]
    elif subs:
        scored = subs[0]

    pred_calls = calls_of(scored) if scored is not None else []
    record = {
        "benchmark": benchmark,
        "eval_config": expected["eval_config"],
        "golden_answers": expected["golden_answers"],
        "prediction": {"tool_calls": pred_calls},
    }
    score = score_record(record)
    reward = 1 if score.get("correct") else 0

    REWARD_PATH.parent.mkdir(parents=True, exist_ok=True)
    REWARD_PATH.write_text(f"{reward}\n", encoding="utf-8")
    DETAILS_PATH.write_text(json.dumps({
        "task_id": expected["task_id"],
        "mode": expected["mode"],
        "n_submissions": len(subs),
        "scored_attempt": None if scored is None else scored.get("attempt"),
        "predicted_tool_calls": pred_calls,
        "golden_answers": expected["golden_answers"],
        "score": score,
        "reward": reward,
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print(f"reward={reward} score={json.dumps(score, default=str)}")


if __name__ == "__main__":
    main()
