"""The reward for one TrialEval task.

Provisional: the rule is pending confirmation by the benchmark organisers, so it is kept in this
one function. Nothing here scores an answer; the errors come from upstream's scorer.
"""

from __future__ import annotations

import math
from typing import Any

# Two errors this close are the same error: upstream's own tolerance for a reproduced result
# (TRIALEVAL_REPLAY_REL_TOLERANCE_V1 and TRIALEVAL_REPLAY_ABS_TOLERANCE_V1).
ERROR_REL_TOLERANCE = 1e-8
ERROR_ABS_TOLERANCE = 1e-10


def score_answer(
    target: Any, records: Any, replays: Any
) -> tuple[Any, float, str | None]:
    """Score an answer's replays with upstream's ``score_replays_v1``; nothing in an answer stops the grader.

    The numbers a script reports are the agent's. Two kinds of finite number are not an answer:

    * one upstream's scorer cannot represent (an interval whose width overflows, or errors whose
      sum overflows, make ``score_replays_v1`` raise): the whole answer is then scored as
      upstream scores a failure;
    * one whose error upstream's accuracy drops from its mean (``_accuracy`` keeps a replay only
      if its error and interval score are finite): that replay is counted as unanswered.

    Parameters
    ----------
    target, records
        The task's grading target and its bank records, in replay order.
    replays
        Upstream's ``AnswerReplaysV1`` for the saved script, or None when it did not reproduce.

    Returns
    -------
    tuple
        Upstream's ``ReplayScoreV1``; the share of replays whose answer enters upstream's error
        mean; and why the answer was scored as a failure, or None.

    Raises
    ------
    RuntimeError
        If the outcomes do not cover the task's replays: a fault of the grader, not of the answer.
    """
    from trialagentbench_verifier.evaluation import replay_scoring as upstream

    if replays is None:
        return upstream.score_replays_v1(target, records, None), 0.0, None
    if [item.replay_index for item in replays.replays] != [
        record.replay_index for record in records
    ]:
        raise RuntimeError("replay outcomes do not cover the bank replays of this task")
    try:
        score = upstream.score_replays_v1(target, records, replays)
        scored = 0
        for record, outcome in zip(records, replays.replays, strict=True):
            if upstream._outcome_report(outcome, target) is None:
                continue
            native = (outcome.estimate, outcome.lower, outcome.upper)
            if upstream._accuracy(target, [(record.truth, native)])[0] is not None:
                scored += 1
    # ValueError includes pydantic's ValidationError; ArithmeticError includes OverflowError.
    except (ValueError, ArithmeticError) as error:
        problem = f"{type(error).__name__}: {' '.join(str(error).split())[:300]}"
        return upstream.score_replays_v1(target, records, None), 0.0, problem
    return score, scored / len(records), None


def trialeval_reward(
    *,
    submitted: bool,
    reproduced: bool,
    answered_share: float,
    error: float | None,
    reference_error: float,
) -> float:
    """Return ``min(1, reference_error / error)`` for a complete answer, otherwise 0.

    Parameters
    ----------
    submitted
        A valid ``response.json`` was handed in.
    reproduced
        The saved script reproduced its result for every target on the original data.
    answered_share
        Share of the replay datasets on which the script reported a usable primary result.
    error
        The answer's normalised absolute error over the replays it answered (upstream's
        ``score_replays_v1``); None when it answered none.
    reference_error
        The bank reference route's normalised absolute error over the replays it answered: all 30,
        but for te_3f1bf6d8674c4d02e812, where it has no report on replay 27.

    Returns
    -------
    float
        1.0 when the answer is at least as accurate as the reference (or within upstream's
        reproduction tolerance of it), the ratio of the two errors when it is less accurate, and
        0.0 without a response, without a reproduced script, with a replay that gave no usable
        answer, or with an error that is not a finite number.

    Raises
    ------
    ValueError
        If an error is negative, the reference error is not a finite number, or the answered
        share is outside [0, 1].
    """
    if not 0.0 <= answered_share <= 1.0:
        raise ValueError("answered_share must lie in [0, 1]")
    if not math.isfinite(reference_error):
        raise ValueError("the reference error must be a finite number")
    if reference_error < 0.0 or (error is not None and error < 0.0):
        raise ValueError("normalised absolute errors cannot be negative")
    # An error that is not a finite number is the answer's doing: no reward, not a grader fault.
    if (
        not (submitted and reproduced)
        or answered_share < 1.0
        or error is None
        or not math.isfinite(error)
    ):
        return 0.0
    if error <= reference_error or math.isclose(
        error, reference_error, rel_tol=ERROR_REL_TOLERANCE, abs_tol=ERROR_ABS_TOLERANCE
    ):
        return 1.0
    return reference_error / error
