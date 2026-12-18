"""Aggregate Harbor trials the way upstream DistDebug-Bench does.

Harbor's job summary averages every trial, so an invalid diagnosis counts as 0.
Upstream instead keeps attempting a bug until it has N schema-valid diagnoses
(distdebug_bench.run) and scores the first N valid ones in run order
(distdebug_bench.score): metrics are averaged over a bug's selected attempts,
then equally over bugs. This script applies that selection to the
``reward.json`` files of one or more Harbor jobs (trials ordered by start time;
directories whose name starts with "_" are skipped), without an upstream checkout.

A trial counts only if its diagnosis is schema-valid (``valid_diagnosis`` 1) and
Harbor kept its reward (``reward_valid`` in result.json). When the agent run fails
with an error whose reward Harbor rejects (e.g. ``RateLimitError``), upstream keeps
no diagnosis for that attempt and retries it, so such a trial is skipped here and
listed, even if its verifier wrote a valid diagnosis.

Bugs with fewer than N valid trials are listed: run more trials for them (for
example another ``harbor run`` on those tasks) and pass every job directory.
To also drop attempts that saw the original issue or fix, convert the jobs with
``harbor_job_to_distdebug.py`` and use upstream ``leakage --quarantine`` and ``score``.

Usage: python aggregate_valid.py <job-dir> [<job-dir> ...] [--attempts N]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from statistics import mean
from typing import TYPE_CHECKING


def bug_of(task_name: str) -> str:
    # "orderlab/distdebug-bench__zookeeper-2845" -> "zookeeper-2845"
    return task_name.rsplit("/", 1)[-1].split("__", 1)[-1]


if TYPE_CHECKING:  # annotations are lazy, so this also runs on older Pythons
    # (bug, started_at, reward or None, reward_valid, exception type, trial name)
    Trial = tuple[str, str, dict | None, bool, str, str]


def trials(job_dirs: list[Path]) -> list[Trial]:
    """(bug, started_at, reward or None, reward_valid, exception type, trial name) per trial."""
    found = []
    for job in job_dirs:
        for result_path in sorted(job.rglob("result.json")):
            if any(part.startswith("_") for part in result_path.relative_to(job).parts):
                continue
            result = json.loads(result_path.read_text())
            if "task_name" not in result:  # job-level result.json
                continue
            reward_path = result_path.parent / "verifier" / "reward.json"
            reward = (
                json.loads(reward_path.read_text()) if reward_path.exists() else None
            )
            exception = (result.get("exception_info") or {}).get("exception_type") or ""
            # reward_valid is Harbor's verdict on whether this trial's reward stands;
            # results without the field count as valid only if nothing failed.
            harbor_valid = result.get("reward_valid", not exception)
            found.append(
                (
                    bug_of(result["task_name"]),
                    result.get("started_at") or "",
                    reward,
                    bool(harbor_valid),
                    exception,
                    result_path.parent.name,
                )
            )
    return found


def aggregate(found: list[Trial], attempts: int) -> dict:
    by_bug: dict[str, list[Trial]] = {}
    for trial in found:
        by_bug.setdefault(trial[0], []).append(trial)
    per_bug, incomplete, harbor_invalid = {}, {}, []
    for bug, runs in sorted(by_bug.items()):
        valid = []
        for _, _, r, harbor_valid, exception, name in sorted(runs, key=lambda t: t[1]):
            if not harbor_valid:
                harbor_invalid.append(
                    {
                        "bug": bug,
                        "trial": name,
                        "exception": exception,
                        "valid_diagnosis": (r or {}).get("valid_diagnosis"),
                    }
                )
            elif r and r.get("valid_diagnosis") == 1:
                valid.append(r)
        selected = valid[:attempts]
        if len(selected) < attempts:
            incomplete[bug] = {"valid": len(selected), "trials": len(runs)}
        if selected:
            keys = [k for k in selected[0] if k != "valid_diagnosis"]
            per_bug[bug] = {k: mean(float(s[k]) for s in selected) for k in keys}
    metrics = sorted({k for b in per_bug.values() for k in b})
    overall = {k: mean(b[k] for b in per_bug.values() if k in b) for k in metrics}
    return {
        "attempts_per_bug": attempts,
        "bugs_scored": len(per_bug),
        "incomplete_bugs": incomplete,
        "skipped_reward_invalid": harbor_invalid,
        "metrics": overall,
        "per_bug": per_bug,
    }


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("jobs", nargs="+", type=Path, help="Harbor job directories")
    parser.add_argument(
        "--attempts",
        type=int,
        default=1,
        help="valid attempts per bug (upstream paper: 3)",
    )
    parser.add_argument("--out", type=Path, help="write the summary JSON here")
    args = parser.parse_args()
    summary = aggregate(trials(args.jobs), args.attempts)
    if args.out:
        args.out.write_text(json.dumps(summary, indent=2) + "\n")
    print(
        f"{summary['bugs_scored']} bugs scored, first {args.attempts} valid attempt(s) each"
    )
    for key, value in summary["metrics"].items():
        print(f"  {key:22} {100 * value:6.2f}%")
    if summary["skipped_reward_invalid"]:
        print(
            f"{len(summary['skipped_reward_invalid'])} trial(s) skipped because Harbor rejected "
            "their reward (reward_valid false), as upstream discards and retries failed attempts:"
        )
        for t in summary["skipped_reward_invalid"]:
            note = (
                " (verifier still saw a valid diagnosis)"
                if t["valid_diagnosis"] == 1
                else ""
            )
            print(f"  {t['bug']} {t['trial']}: {t['exception'] or 'no reward'}{note}")
    if summary["incomplete_bugs"]:
        print(
            f"{len(summary['incomplete_bugs'])} bug(s) have fewer than {args.attempts} valid attempts "
            "(averaged over what they have, omitted if none); run more trials for them:"
        )
        for bug, n in summary["incomplete_bugs"].items():
            print(f"  {bug}: {n['valid']} valid of {n['trials']} trial(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
