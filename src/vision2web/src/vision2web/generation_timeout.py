"""Evidence for an upstream coding deadline, independent of the grading result."""

import math
from datetime import datetime


def native_deadline(result, limit):
    """Return only the pinned native engine's single-attempt timeout fields."""
    if type(limit) not in (int, float) or not math.isfinite(limit) or limit <= 0:
        raise ValueError("Invalid generation timeout")
    error = f"Claude Code timed out after {limit:g}s"
    expected = {
        "status": "timeout",
        "error": error,
        "attempt_count": 1,
        "retry_count": 0,
        "attempts_history": [{"attempt": 1, "status": "timeout", "error": error}],
        "conversation": [],
    }
    if (
        not isinstance(result, dict)
        or any(result.get(key) != value for key, value in expected.items())
        or type(result["attempt_count"]) is not int
        or type(result["retry_count"]) is not int
        or type(result["attempts_history"][0]["attempt"]) is not int
    ):
        raise ValueError("Expected a single native generation timeout")
    duration = result.get("duration")
    if type(duration) not in (int, float) or not math.isfinite(duration) or duration < limit:
        raise ValueError("Native generation ended before its timeout")
    try:
        start = datetime.fromisoformat(result["start_time"])
        end = datetime.fromisoformat(result["end_time"])
        elapsed = (end - start).total_seconds()
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Missing native generation timing") from exc
    if not math.isclose(elapsed, duration, rel_tol=0, abs_tol=1e-5):
        raise ValueError("Native generation timeout timing mismatch")
    return {
        **expected,
        "start_time": result["start_time"],
        "end_time": result["end_time"],
        "duration": duration,
    }
