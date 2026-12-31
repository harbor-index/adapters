"""Shared fail-closed classification for independent parity artifacts.

Harbor can grade a partial submission after a scored agent exception. Explicitly
allow its documented scored exception types; unknown and infrastructure errors
are not valid evidence even if a malformed result includes a number.
"""

SCORED_AGENT_EXCEPTIONS = frozenset({
    "NonZeroAgentExitCodeError", "AgentTimeoutError",
    "ContextWindowExceededError", "OutputTokenExceededError",
    "ContextLengthExceededError", "OutputLengthExceededError",
    "AgentSafetyRefusalError", "ContentPolicyViolationError",
})


def scored_agent_exception(row):
    info = row.get("exception_info")
    if info is None:
        return None
    name = info.get("exception_type") if isinstance(info, dict) else None
    if name not in SCORED_AGENT_EXCEPTIONS:
        raise ValueError(f"Unscored infrastructure/unknown exception: {name!r}")
    return name
