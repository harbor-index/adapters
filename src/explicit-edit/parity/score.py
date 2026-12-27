"""Score Explicit Edit parity runs from both sides with the original's first-exact rule.

The original benchmark (scripts/run-harness-batch.mjs @ 6d2769d, no recoveries) passes
a trial only when ALL of these hold:
  1. the agent process exited 0
  2. it did not time out
  3. its Codex JSON stream has no top-level "error" or "turn.failed" event
     (scripts/harness-runtime.mjs inspectHarnessOutput)
  4. the workspace matches the expected files byte for byte

Harbor's verifier only sees (4), and Harbor still grades trials that end in
AgentTimeoutError or NonZeroAgentExitCodeError. This script therefore reports two
scores per run:
  raw    (4) only: the Harbor reward / the original's comparison.exactMatch
  gated  (1)-(4): the original's definition, applied to both sides (parity metric)

Infrastructure failures are not scored. They make a run incomplete and must be
rerun:
  original  a trial whose result has "error" (the harness threw), unless the throw
            came from the workspace comparison (that is scored 0, as on the Harbor
            side, where verify.py scores an unreadable workspace 0); a trial with no
            comparison.json
  Harbor    configuration, environment and verifier exceptions (for example
            AgentAuthenticationError, ModelNotFoundError, RewardFileNotFoundError),
            no 0/1 reward, or no agent/codex.txt
Codex exiting non-zero is an agent failure on both sides. Harbor refines that exit
into subclasses of NonZeroAgentExitCodeError from Codex's output (ApiRateLimitError,
ApiInternalServerError, ContextWindowExceededError, AgentSafetyRefusalError, ...);
the original records exitCode != 0 for the same runs and scores them 0, so these
count as non-zero exits here, even when Harbor marks their reward as not valid.
Codex error events, including provider or network errors, fail the trial on the
original side, so they fail it here too; they are also counted separately.
A run whose configuration is broken (every trial fails to authenticate, say) has to
be fixed and rerun on both sides.

Usage:
  python score.py --manifest ../src/explicit_edit/parity_tasks.json \
      --harbor JOB_DIR [JOB_DIR ...] --original RUN_DIR [RUN_DIR ...] \
      [--timeout 120] [--json OUT]

Each --harbor value is one Harbor job directory (one run); each --original value is
one original run directory (results/<run-id>, containing trials/). Only first
attempts are scored.
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from datetime import datetime
from pathlib import Path

TASK_PREFIX = "explicit-edit/explicit-edit__"
AGENT = "codex"
DEFAULT_TIMEOUT_SEC = 120.0
NEAR_LIMIT_SEC = 10.0
TIMEOUT = "AgentTimeoutError"
# Codex ran and exited non-zero. Harbor's codex agent raises NonZeroAgentExitCodeError
# or one of these subclasses, picked from Codex's output (harbor/agents/installed/base.py).
NON_ZERO_EXITS = frozenset(
    {
        "NonZeroAgentExitCodeError",
        "ApiError",
        "ApiRateLimitError",
        "ApiUsageLimitError",
        "ApiInternalServerError",
        "ApiOverloadedError",
        "ApiConnectionClosedError",
        "ApiResponseStalledError",
        "UnknownApiError",
        "NetworkConnectionError",
        "OutputTokenExceededError",
        "ContextWindowExceededError",
        "ContextLengthExceededError",
        "OutputLengthExceededError",
        "AgentSafetyRefusalError",
    }
)
AGENT_FAILURES = NON_ZERO_EXITS | {TIMEOUT}
# Diagnostic only: matched against the event's error message, never the whole event.
PROVIDER_HINT = re.compile(
    r"\b(reconnecting|stream disconnected|rate.?limit|too many requests|overloaded"
    r"|429|500|502|503|504|timed out|timeout)\b",
    re.IGNORECASE,
)
# Frames that mark a throw from the workspace comparison (src/suites/explicit-edit/files.ts).
COMPARISON_FRAME = re.compile(r"compareExplicitFiles|explicit-edit[/\\]files\.ts")


class RunError(ValueError):
    """The directory is not a usable run (wrong agent, recoveries, unreadable result)."""


def codex_error_events(stream: Path) -> list[dict]:
    """Top-level "error"/"turn.failed" events, parsed like upstream (bad lines skipped)."""
    events = []
    for line in stream.read_text(encoding="utf-8", errors="replace").split("\n"):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("type") in ("error", "turn.failed"):
            events.append(event)
    return events


def _error_message(event: dict) -> str:
    message = event.get("message")
    error = event.get("error")
    if isinstance(error, dict):
        message = error.get("message", message)
    elif isinstance(error, str) and not message:
        message = error
    return message if isinstance(message, str) else ""


def _is_provider_error(event: dict) -> bool:
    return bool(PROVIDER_HINT.search(_error_message(event)))


def _load_json(path: Path) -> dict:
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise RunError(f"{path}: {error}") from error
    if not isinstance(data, dict):
        raise RunError(f"{path}: not a JSON object")
    return data


def _binary_reward(value: object) -> bool | None:
    """True/False for a 0/1 reward, None for anything else."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return {0: False, 1: True}.get(value)


def harbor_timeout(config: dict, base: float) -> float:
    """The agent time limit Harbor applied: override or task timeout, times the multiplier."""
    agent = config.get("agent") or {}
    limit = agent.get("override_timeout_sec") or base
    multiplier = config.get("agent_timeout_multiplier") or config.get("timeout_multiplier") or 1.0
    limit *= multiplier
    if agent.get("max_timeout_sec"):
        limit = min(limit, agent["max_timeout_sec"])
    return float(limit)


def _seconds(span: dict | None) -> float | None:
    if not span or not span.get("started_at") or not span.get("finished_at"):
        return None
    start = datetime.fromisoformat(span["started_at"].replace("Z", "+00:00"))
    end = datetime.fromisoformat(span["finished_at"].replace("Z", "+00:00"))
    return (end - start).total_seconds()


def _codex_session_seconds(trial: Path) -> float | None:
    """Wall time between the first and last event Codex logged itself."""
    stamps = []
    for rollout in (trial / "agent" / "sessions").rglob("*.jsonl"):
        for line in rollout.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                stamp = json.loads(line).get("timestamp")
            except (ValueError, AttributeError):
                continue
            if stamp:
                stamps.append(datetime.fromisoformat(stamp.replace("Z", "+00:00")))
    return (max(stamps) - min(stamps)).total_seconds() if len(stamps) > 1 else None


def harbor_trials(job: Path, base_timeout: float = DEFAULT_TIMEOUT_SEC) -> list[dict]:
    rows = []
    for result_file in sorted(job.glob("*/result.json")):
        trial = result_file.parent
        result = _load_json(result_file)
        agent = (result.get("agent_info") or {}).get("name")
        if agent != AGENT:
            raise RunError(f"{trial}: agent is {agent!r}, expected {AGENT!r}")
        task_id = (result.get("task_name") or "").removeprefix(TASK_PREFIX)
        exception = (result.get("exception_info") or {}).get("exception_type")
        rewards = (result.get("verifier_result") or {}).get("rewards") or {}
        reward = _binary_reward(rewards.get("reward"))
        stream = trial / "agent" / "codex.txt"
        if exception is not None and exception not in AGENT_FAILURES:
            reason = exception
        elif reward is None:
            reason = f"no 0/1 reward ({rewards.get('reward')!r})"
        elif exception is None and not result.get("reward_valid"):
            reason = "reward not valid"
        elif not stream.is_file():
            reason = "missing agent/codex.txt"
        else:
            reason = None
        errors = codex_error_events(stream) if reason is None else []
        execution = _seconds(result.get("agent_execution"))
        session = _codex_session_seconds(trial)
        limit = harbor_timeout(result.get("config") or {}, base_timeout)
        rows.append(
            {
                "taskId": task_id,
                "trial": trial.name,
                "infra": reason is not None,
                "infraReason": reason,
                "exception": exception,
                "raw": reward is True,
                "timedOut": exception == TIMEOUT,
                "nonZeroExit": exception in NON_ZERO_EXITS,
                "errorEvents": len(errors),
                "providerErrorEvents": sum(_is_provider_error(e) for e in errors),
                "seconds": execution,
                # Only meaningful when Codex ran to completion: a killed run stops logging early.
                "harborOverheadSeconds": (execution - session)
                if execution is not None and session is not None and exception != TIMEOUT
                else None,
                "nearLimit": exception == TIMEOUT or (execution is not None and execution >= limit - NEAR_LIMIT_SEC),
                "upstreamPassed": None,
            }
        )
    return rows


def original_trials(run: Path, timeout: float = DEFAULT_TIMEOUT_SEC) -> list[dict]:
    rows = []
    for result_file in sorted((run / "trials").glob("*/result.json")):
        trial = result_file.parent
        result = _load_json(result_file)
        if (result.get("attempt") or 1) != 1:
            continue  # retries are not first attempts
        if "recovery" in result:
            raise RunError(f"{trial}: run used oracle recoveries; parity needs --oracle-recoveries 0")
        error = result.get("error")
        comparison_file = trial / "comparison.json"
        comparison: dict = {}
        if error:
            # A throw while comparing the workspace scores 0 (verify.py does the same);
            # any other throw is an infrastructure failure.
            reason = None if COMPARISON_FRAME.search(str(error)) else (str(error).splitlines() or [""])[0]
        elif not comparison_file.is_file():
            reason = "missing comparison.json"
        else:
            reason = None
            comparison = _load_json(comparison_file)
        timed_out = bool(result.get("timedOut"))
        errors = result.get("errors") or []
        seconds = result.get("processSeconds")
        rows.append(
            {
                "taskId": result.get("taskId"),
                "trial": trial.name,
                "infra": reason is not None,
                "infraReason": reason,
                "exception": None,
                "raw": comparison.get("exactMatch") is True,
                "timedOut": timed_out,
                # Upstream requires exitCode === 0; a signal kill leaves exitCode null.
                "nonZeroExit": not timed_out and result.get("exitCode") != 0,
                "errorEvents": len(errors),
                "providerErrorEvents": sum(_is_provider_error(e) for e in errors if isinstance(e, dict)),
                "seconds": seconds,
                "harborOverheadSeconds": None,
                "nearLimit": timed_out or (seconds is not None and seconds >= timeout - NEAR_LIMIT_SEC),
                "upstreamPassed": result.get("passed") if not error else None,
            }
        )
    return rows


def gated(row: dict) -> bool:
    return row["raw"] and not row["timedOut"] and not row["nonZeroExit"] and row["errorEvents"] == 0


def summarize_run(label: str, rows: list[dict], task_ids: list[str]) -> dict:
    by_task: dict[str, list[dict]] = {}
    for row in rows:
        by_task.setdefault(row["taskId"], []).append(row)
    duplicates = sorted(t for t, rs in by_task.items() if len(rs) > 1)
    unknown = sorted(set(by_task) - set(task_ids))
    infra = [r for r in rows if r["infra"]]
    scored = {t: rs[0] for t, rs in by_task.items() if t in task_ids and not rs[0]["infra"]}
    missing = sorted(set(task_ids) - set(scored))
    overheads = [r["harborOverheadSeconds"] for r in rows if r["harborOverheadSeconds"] is not None]
    mismatched = [t for t, r in scored.items() if r["upstreamPassed"] is not None and r["upstreamPassed"] != gated(r)]
    complete = not (missing or duplicates or unknown or mismatched)
    n = len(task_ids)
    return {
        "run": label,
        "complete": complete,
        "rawScore": sum(r["raw"] for r in scored.values()) / n if complete else None,
        "gatedScore": sum(gated(r) for r in scored.values()) / n if complete else None,
        "rawPasses": sum(r["raw"] for r in scored.values()),
        "gatedPasses": sum(gated(r) for r in scored.values()),
        "scoredTrials": len(scored),
        "missingOrInfra": missing,
        "infraTrials": [{"taskId": r["taskId"], "trial": r["trial"], "reason": r["infraReason"]} for r in infra],
        "duplicateTasks": duplicates,
        "unknownTasks": unknown,
        "rawPassButGatedFail": sorted(t for t, r in scored.items() if r["raw"] and not gated(r)),
        # Original side: our gated result must equal upstream's own "passed".
        "upstreamPassedMismatch": sorted(
            t for t, r in scored.items() if r["upstreamPassed"] is not None and r["upstreamPassed"] != gated(r)
        ),
        "timeouts": sum(r["timedOut"] for r in scored.values()),
        "nonZeroExits": sum(r["nonZeroExit"] for r in scored.values()),
        "trialsWithErrorEvents": sum(r["errorEvents"] > 0 for r in scored.values()),
        "trialsWithProviderErrorEvents": sum(r["providerErrorEvents"] > 0 for r in scored.values()),
        "nearTimeLimit": sorted(t for t, r in scored.items() if r["nearLimit"]),
        "harborOverheadSeconds": {
            "n": len(overheads),
            "mean": statistics.fmean(overheads) if overheads else None,
            "max": max(overheads) if overheads else None,
        },
    }


def mean_sem(values: list[float]) -> dict:
    if not values:
        return {"n": 0, "mean": None, "sem": None, "min": None, "max": None}
    sem = statistics.stdev(values) / math.sqrt(len(values)) if len(values) > 1 else None
    return {"n": len(values), "mean": statistics.fmean(values), "sem": sem, "min": min(values), "max": max(values)}


def overlap(a: dict, b: dict) -> bool | None:
    if a["n"] == 0 or b["n"] == 0:
        return None
    return a["min"] <= b["max"] and b["min"] <= a["max"]


def report(harbor_runs: list[dict], original_runs: list[dict]) -> dict:
    out = {"harbor": {"runs": harbor_runs}, "original": {"runs": original_runs}}
    for side in ("harbor", "original"):
        runs = [r for r in out[side]["runs"] if r["complete"]]
        out[side]["raw"] = mean_sem([r["rawScore"] for r in runs])
        out[side]["gated"] = mean_sem([r["gatedScore"] for r in runs])
        out[side]["incompleteRuns"] = [r["run"] for r in out[side]["runs"] if not r["complete"]]
    out["rangesOverlap"] = {
        metric: overlap(out["harbor"][metric], out["original"][metric]) for metric in ("raw", "gated")
    }
    return out


def _fmt(stats: dict) -> str:
    if not stats["n"]:
        return "n/a"
    sem = f" ± {stats['sem'] * 100:.2f}" if stats["sem"] is not None else ""
    return f"{stats['mean'] * 100:.2f}{sem} (n={stats['n']}, range {stats['min'] * 100:.2f}–{stats['max'] * 100:.2f})"


def print_report(result: dict) -> None:
    for side in ("original", "harbor"):
        print(f"== {side}")
        for run in result[side]["runs"]:
            flag = "" if run["complete"] else (
                f"  INCOMPLETE: rerun {run['missingOrInfra']} {run['duplicateTasks']} {run['unknownTasks']}"
                f" mismatch {run['upstreamPassedMismatch']}"
            )
            print(
                f"  {run['run']}: gated {run['gatedPasses']}/{run['scoredTrials']}, raw {run['rawPasses']}/{run['scoredTrials']}"
                f" | timeouts {run['timeouts']}, non-zero exits {run['nonZeroExits']},"
                f" error events {run['trialsWithErrorEvents']} (provider {run['trialsWithProviderErrorEvents']}),"
                f" near limit {len(run['nearTimeLimit'])}{flag}"
            )
            if run["rawPassButGatedFail"]:
                print(f"    raw pass but gated fail: {run['rawPassButGatedFail']}")
            if run["harborOverheadSeconds"]["n"]:
                o = run["harborOverheadSeconds"]
                print(f"    Harbor overhead vs Codex session: mean {o['mean']:.1f}s, max {o['max']:.1f}s")
        print(f"  gated (parity metric): {_fmt(result[side]['gated'])}")
        print(f"  raw (workspace only):  {_fmt(result[side]['raw'])}")
    print(f"ranges overlap: {result['rangesOverlap']}")


def load_task_ids(manifest: Path) -> list[str]:
    data = _load_json(manifest)
    try:
        ids = [entry["id"] for entry in data["included"]]
    except (KeyError, TypeError) as error:
        raise RunError(f"{manifest}: expected {{'included': [{{'id': ...}}, ...]}}") from error
    if not ids or not all(isinstance(i, str) for i in ids) or len(set(ids)) != len(ids):
        raise RunError(f"{manifest}: task IDs must be unique non-empty strings")
    return ids


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", type=Path, required=True, help="parity_tasks.json")
    parser.add_argument("--harbor", type=Path, nargs="*", default=[], help="Harbor job dirs, one per run")
    parser.add_argument("--original", type=Path, nargs="*", default=[], help="original run dirs, one per run")
    parser.add_argument(
        "--timeout", type=float, default=DEFAULT_TIMEOUT_SEC, help="per-attempt agent timeout in seconds (default 120)"
    )
    parser.add_argument("--json", type=Path, help="write the full report here")
    args = parser.parse_args()

    try:
        task_ids = load_task_ids(args.manifest)
        harbor_runs = [summarize_run(str(job), harbor_trials(job, args.timeout), task_ids) for job in args.harbor]
        original_runs = [
            summarize_run(str(run), original_trials(run, args.timeout), task_ids) for run in args.original
        ]
    except RunError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    result = report(harbor_runs, original_runs)
    print_report(result)
    if args.json:
        args.json.write_text(json.dumps(result, indent=2) + "\n")
    incomplete = result["harbor"]["incompleteRuns"] + result["original"]["incompleteRuns"]
    return 1 if incomplete else 0


if __name__ == "__main__":
    sys.exit(main())
