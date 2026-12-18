"""Convert a Harbor job directory into the upstream DistDebug-Bench results layout.

    <out>/<bug>/run-NN/diagnosis.json        (only if the agent left one and Harbor kept the
                                             trial's reward; see below)
    <out>/<bug>/run-NN/trajectory.json       (Mini-SWE-Agent native trace if present, else Harbor's
                                             agent/trajectory.json (ATIF) converted to the same
                                             message format, so any agent's run can be screened)
    <out>/<bug>/run-NN/session_stats.json    (tokens / cost from Harbor's result.json)
    <out>/<bug>/run-NN/harbor_trial.txt      (source trial directory)

The upstream tools can then be run unchanged on Harbor results:

    python -m distdebug_bench.score   <out> --subset lite --attempts 1
    python -m distdebug_bench.leakage <out>

Trials of the same bug are numbered run-01, run-02, ... in start-time order.
Directories whose name starts with "_" (e.g. ``_infra_failures``, ``_excluded``) are skipped.
Trials with neither trace are listed at the end: upstream ``leakage`` cannot screen them.
A trial whose reward Harbor rejected (``reward_valid`` false, e.g. the agent hit ``RateLimitError``)
gets no ``diagnosis.json`` and a ``failed_reason`` in ``session_stats.json``: upstream keeps no
diagnosis for an attempt whose agent run failed and retries it, so ``score`` skips it here too.
<out-dir> must not exist or be empty, so no file from an earlier export can be read as part of
a new trial's run; export each job (or set of jobs) into a fresh directory.

``--redact-env NAME`` (repeatable) replaces the value of environment variable NAME with
``<REDACTED>`` in the copied files, including copies that the terminal line-wrapped.
Harbor's mini-swe-agent log echoes the API key, and an agent that reads
``/logs/agent/mini-swe-agent.txt`` copies it into its trajectory.

Usage: python harbor_job_to_distdebug.py <harbor-job-dir | dir-of-jobs> <out-dir> [--redact-env NAME ...]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path


def bug_of(task_name: str) -> str:
    # "orderlab/distdebug-bench__zookeeper-2845" -> "zookeeper-2845"
    return task_name.rsplit("/", 1)[-1].split("__", 1)[-1]


def secret_patterns(names: list[str]) -> list[re.Pattern[str]]:
    patterns = []
    for name in names:
        value = os.environ.get(name)
        if not value:
            sys.exit(f"--redact-env {name}: variable is not set")
        # Allow a (possibly JSON-escaped) line break between any two characters.
        patterns.append(re.compile(r"(?:\\\\n|\\n|\n)?".join(map(re.escape, value))))
    return patterns


def redact(text: str, patterns: list[re.Pattern[str]]) -> str:
    for pattern in patterns:
        text = pattern.sub("<REDACTED>", text)
    return text


def copy_redacted(src: Path, dst: Path, patterns: list[re.Pattern[str]]) -> None:
    dst.write_text(
        redact(src.read_text(errors="surrogateescape"), patterns),
        errors="surrogateescape",
    )


def atif_messages(trajectory: dict) -> list[dict]:
    """Harbor ATIF steps as Mini-SWE-Agent-style messages, the format upstream ``leakage`` reads.

    system/user steps become system/user messages; an agent step becomes an assistant message
    (text, reasoning, tool calls) followed by one ``role: tool`` message per observation result.
    Subagent trajectories are appended after the parent's steps.
    """
    messages: list[dict] = []
    for step in trajectory.get("steps") or []:
        source = step.get("source")
        if source in ("system", "user"):
            messages.append({"role": source, "content": step.get("message")})
            continue
        calls = [
            {
                "type": "function",
                "function": {
                    "name": c.get("function_name"),
                    "arguments": json.dumps(c.get("arguments")),
                },
            }
            for c in step.get("tool_calls") or []
        ]
        messages.append(
            {
                "role": "assistant",
                "content": step.get("message"),
                "reasoning_content": step.get("reasoning_content"),
                "tool_calls": calls,
            }
        )
        for result in (step.get("observation") or {}).get("results") or []:
            messages.append({"role": "tool", "content": result.get("content")})
    for sub in trajectory.get("subagent_trajectories") or []:
        messages.extend(
            m for m in atif_messages(sub) if m["role"] not in ("system", "user")
        )
    return messages


def convert(
    job: Path, out: Path, patterns: list[re.Pattern[str]]
) -> tuple[int, int, list[str]]:
    """Export ``job`` into the empty directory ``out``; returns (trials, bugs, unscreened trial names)."""
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise SystemExit(
            f"{out} is not empty: export into a new directory, so no diagnosis or trace "
            "from an earlier export is scored as part of a new trial"
        )
    trials = []
    # Works for one job (<job>/<trial>/result.json) or a directory of per-task jobs.
    for result_path in sorted(job.rglob("result.json")):
        if any(part.startswith("_") for part in result_path.relative_to(job).parts):
            continue
        result = json.loads(result_path.read_text())
        if "task_name" not in result:
            continue  # job-level result.json
        trials.append((result.get("started_at") or "", result_path.parent, result))
    trials.sort(key=lambda t: (bug_of(t[2]["task_name"]), t[0]))
    counts: dict[str, int] = {}
    unscreened: list[str] = []
    rejected: list[str] = []
    for _, trial_dir, result in trials:
        bug = bug_of(result["task_name"])
        counts[bug] = counts.get(bug, 0) + 1
        run_dir = out / bug / f"run-{counts[bug]:02d}"
        run_dir.mkdir(
            parents=True
        )  # fresh: out was empty and run numbers are unique per bug
        diagnosis = trial_dir / "artifacts" / "workspace" / "diagnosis.json"
        exception = (result.get("exception_info") or {}).get("exception_type")
        # Harbor's verdict on whether the trial's reward stands; older results lack the field.
        reward_valid = result.get("reward_valid", exception is None)
        if not reward_valid:
            rejected.append(f"{trial_dir.name}: {exception or 'no reward'}")
        elif diagnosis.is_file():
            copy_redacted(diagnosis, run_dir / "diagnosis.json", patterns)
        trace = trial_dir / "agent" / "mini-swe-agent.trajectory.json"
        atif = trial_dir / "agent" / "trajectory.json"
        if trace.is_file():
            copy_redacted(trace, run_dir / "trajectory.json", patterns)
        elif atif.is_file():
            converted = {
                "messages": atif_messages(
                    json.loads(atif.read_text(errors="surrogateescape"))
                )
            }
            converted["info"] = {
                "converted_from": "harbor-atif",
                "source": str(atif.resolve()),
            }
            text = json.dumps(converted, indent=2, ensure_ascii=False)
            (run_dir / "trajectory.json").write_text(
                redact(text, patterns) + "\n", errors="surrogateescape"
            )
        else:
            unscreened.append(trial_dir.name)
        agent = result.get("agent_result") or {}
        stats = {
            "input_tokens": agent.get("n_input_tokens"),
            "input_cached_tokens": agent.get("n_cache_tokens"),
            "output_tokens": agent.get("n_output_tokens"),
            "total_tokens": (agent.get("n_input_tokens") or 0)
            + (agent.get("n_output_tokens") or 0),
            "cost": agent.get("cost_usd"),
            "harbor_exception": (result.get("exception_info") or {}).get(
                "exception_type"
            ),
            "harbor_rewards": (result.get("verifier_result") or {}).get("rewards"),
            "harbor_reward_valid": bool(reward_valid),
            "failed_reason": None
            if reward_valid
            else f"Harbor rejected the trial's reward ({exception or 'no reward'})",
        }
        (run_dir / "session_stats.json").write_text(json.dumps(stats, indent=2) + "\n")
        (run_dir / "harbor_trial.txt").write_text(str(trial_dir.resolve()) + "\n")
    return len(trials), len(counts), unscreened, rejected


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("job", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--redact-env", action="append", default=[])
    args = ap.parse_args()
    n_trials, n_bugs, unscreened, rejected = convert(
        args.job, args.out, secret_patterns(args.redact_env)
    )
    print(f"Converted {n_trials} trials of {n_bugs} bugs into {args.out}")
    if rejected:
        print(
            f"{len(rejected)} trial(s) exported without diagnosis.json because Harbor rejected "
            "their reward (reward_valid false); upstream would retry them:"
        )
        for line in rejected:
            print(f"  {line}")
    if unscreened:
        print(
            f"{len(unscreened)} trial(s) have no agent trace, so upstream leakage cannot screen them:"
        )
        for name in unscreened:
            print(f"  {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
