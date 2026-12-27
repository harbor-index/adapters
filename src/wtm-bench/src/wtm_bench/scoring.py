"""Keep workbook grading distinct from execution-history-dependent WTM score."""
from dataclasses import asdict
from pathlib import Path


def grade_workbook(generated, target, initial):
    from scorer_v2 import compute_reward
    if not Path(generated).is_file():
        return {"cell_grade": 0.0, "missing_output": True}
    try:
        result = compute_reward(str(generated), str(target), str(initial), mode="values_only")
    except Exception as error:
        # benchmark.run_task also leaves the workbook grade at zero on failure.
        return {"cell_grade": 0.0, "missing_output": False,
                "grading_error": type(error).__name__ + ': ' + str(error)}
    return {"cell_grade": round(min(1.0, result.total_reward), 4),
            "components": asdict(result), "missing_output": False}


def score_rollout(generated, target, initial, tool_successes):
    """Mirror benchmark.py:467-501 using actual recorded execution statuses.

    For offline comparisons only. Generic Harbor agents provide no WTM history;
    their primary reward is the workbook metric, without a fabricated step bonus.
    """
    if any(type(x) is not bool for x in tool_successes):
        raise ValueError("Execution history must contain recorded boolean statuses")
    any_success = any(tool_successes)
    step_reward = (0.05 if all(tool_successes) else -0.05) if tool_successes else 0.0
    grade = 0.0
    if any_success and Path(generated).is_file():
        try:
            from scorer_v2 import compute_reward
            grade = min(1.0, compute_reward(str(generated), str(target), str(initial), mode="values_only").total_reward)
        except Exception:
            pass  # Upstream catches grading failures and leaves the grade at zero.
    score = min(1.0, grade + max(0.0, step_reward)) if grade > 0 or any_success else 0.0
    return {"cell_grade": round(grade, 4), "score": round(score, 4),
            "step_reward": step_reward, "any_success": any_success,
            "tool_rewards": [0.05 if ok else -0.05 for ok in tool_successes]}
