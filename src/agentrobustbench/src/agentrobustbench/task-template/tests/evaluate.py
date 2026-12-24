#!/usr/bin/env python3
"""Verifier for AgentRobustBench Harbor tasks.

Picks the assistant message the original runner would score, parses its raw
text with the vendored upstream parser (the log holds only the raw message),
scores it with the vendored upstream scorer, and writes reward 1/0
(correct / incorrect). The mean reward over tasks is upstream
eval_results.py's overall accuracy, not the paper's Table 2 metrics.

Which message is scored, mirroring scripts/run_eval.py:
* single (clean, observation, action, reward): the first submission.
* transition: if the first submission has no tool call, no error was injected
  and the first submission is scored (run_transition_pass returns pass 1).
  Otherwise the second submission (the reply to the injected error) is scored;
  if there is none, the prediction is empty.

Failures caused by the agent's output (missing, empty or unparseable
submissions, or a prediction the scorer rejects) score 0. Failures of the
verifier's own inputs (expected.json, the vendored scorer) raise, so no reward
is written and Harbor leaves the trial unscored.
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
    # Verifier inputs: any failure here is a verifier error, not a score.
    expected = json.loads(EXPECTED_PATH.read_text(encoding="utf-8"))
    benchmark = expected["benchmark"]
    golden = expected["golden_answers"]
    eval_config = expected["eval_config"]
    if not isinstance(golden, list) or not golden:
        raise RuntimeError("expected.json has no golden answers")

    subs = load_submissions()
    errors = []

    def calls_of(sub):
        # Agent output: a parser failure means no tool call was found.
        try:
            return parse_tool_calls((sub or {}).get("raw_output") or "", benchmark)
        except Exception as exc:  # noqa: BLE001
            errors.append(f"parse: {type(exc).__name__}: {exc}")
            return []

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
        "eval_config": eval_config,
        "golden_answers": golden,
        "prediction": {"tool_calls": pred_calls},
    }
    try:
        score = score_record(record)
    except Exception as exc:  # noqa: BLE001
        # The scorer handles the golden answers (checked by the oracle), so a
        # failure here comes from the agent's prediction: score it 0.
        errors.append(f"score: {type(exc).__name__}: {exc}")
        score = {"correct": False}
    reward = 1 if score.get("correct") else 0

    REWARD_PATH.parent.mkdir(parents=True, exist_ok=True)
    DETAILS_PATH.write_text(json.dumps({
        "task_id": expected["task_id"],
        "mode": expected["mode"],
        "n_submissions": len(subs),
        "scored_attempt": None if scored is None else scored.get("attempt"),
        "predicted_tool_calls": pred_calls,
        "golden_answers": golden,
        "score": score,
        "errors": errors,
        "reward": reward,
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    REWARD_PATH.write_text(f"{reward}\n", encoding="utf-8")
    print(f"reward={reward} score={json.dumps(score, default=str)}")


if __name__ == "__main__":
    main()
