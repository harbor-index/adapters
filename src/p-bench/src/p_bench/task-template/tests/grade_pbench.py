#!/usr/bin/env python3
"""Grade one P-Bench task: Raw and Strict metrics.

Reimplemented independently from the documented upstream Fisher-R1
evaluate.py behavior (see docs/SOURCES.md) -- this file does not import or
execute any Fisher-R1 code, since that repository's license is unresolved.

Strict reward (primary, written to reward.txt) requires both the correct
decision AND a p-value within 0.5 of the gold p-value in two-tailed
z-space (floored at 2.2e-16, clipped at z=10). Raw (correct decision only)
is additionally reported in metrics.json.
"""

import json
import math
import os
import statistics
from pathlib import Path

STRICT_THRESHOLD = 0.5
P_VALUE_FLOOR = 2.2e-16
DECISIONS = {"reject", "fail_to_reject"}

# Env var overrides exist only so this script can be differential-tested on
# the host without Docker; Harbor always runs it with these unset, so
# production behavior is exactly the hardcoded paths below.
ANSWER_PATH = Path(os.environ.get("PBENCH_ANSWER_PATH", "/workspace/answer.json"))
ANSWER_KEY_PATH = Path(
    os.environ.get("PBENCH_ANSWER_KEY_PATH", str(Path(__file__).parent / "answer_key.json"))
)
REWARD_PATH = Path(os.environ.get("PBENCH_REWARD_PATH", "/logs/verifier/reward.txt"))
METRICS_PATH = Path(os.environ.get("PBENCH_METRICS_PATH", "/logs/verifier/metrics.json"))


def p_to_z(p_value) -> float:
    p_value = float(p_value)
    if not math.isfinite(p_value) or not (0.0 <= p_value <= 1.0):
        raise ValueError(f"p-value must be finite and in [0, 1], got {p_value!r}")
    p_value = max(p_value, P_VALUE_FLOOR)
    if p_value >= 1:
        return 0.0
    return min(statistics.NormalDist().inv_cdf(1 - p_value / 2), 10.0)


def main() -> None:
    gold = json.loads(ANSWER_KEY_PATH.read_text())
    gold_decision = gold["decision"]
    gold_p_value = float(gold["p_value"])
    assert gold_decision in DECISIONS, f"bad gold decision: {gold_decision!r}"

    raw = False
    strict = False
    predicted = None
    error = None
    try:
        predicted = json.loads(ANSWER_PATH.read_text())
        pred_decision = predicted.get("decision")
        pred_p_value = predicted.get("p_value")
        if pred_decision not in DECISIONS:
            raise ValueError(
                f"decision must be one of {sorted(DECISIONS)}, got {pred_decision!r}"
            )
        raw = pred_decision == gold_decision
        if raw and pred_p_value is not None:
            strict = abs(p_to_z(pred_p_value) - p_to_z(gold_p_value)) < STRICT_THRESHOLD
    except FileNotFoundError:
        error = "answer.json not found at /workspace/answer.json"
    except (json.JSONDecodeError, ValueError, TypeError, KeyError) as exc:
        error = f"{type(exc).__name__}: {exc}"

    REWARD_PATH.parent.mkdir(parents=True, exist_ok=True)
    REWARD_PATH.write_text("1\n" if strict else "0\n")
    METRICS_PATH.write_text(
        json.dumps(
            {"raw": raw, "strict": strict, "error": error, "predicted": predicted},
            indent=2,
        )
    )
    print(f"raw={raw} strict={strict} error={error}")


if __name__ == "__main__":
    main()
