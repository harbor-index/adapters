"""Official pooled AgentIF metrics from a Harbor job.

    uv run agentif-aggregate jobs/<job-dir> [--json out.json]

Harbor's job score is the mean of each task's `reward` (that task's ISR). AgentIF's official
numbers are pooled instead:

- CSR = passed / scored over every constraint of every instruction (micro average), and
- ISR = instructions whose scored constraints all pass / instructions with >= 1 scored
  constraint.

This script feeds the per-task upstream results the verifier saved
(`verifier/agentif_result.json`) to the unmodified upstream ``compute_accuracy``, so the pooled
numbers are computed by upstream code. It reports the Harbor task-level mean separately and
never mixes the two. Trials that errored (judge failure, missing key, agent crash) are listed
as errors: they are not scored and the pooled result is marked incomplete.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib.util
import io
import json
import sys
from pathlib import Path

from .adapter import EXPECTED_TASKS

UPSTREAM_CODE_DIR = Path(__file__).resolve().parent / "upstream" / "code4eval"


def load_evaluation_module():
    if str(UPSTREAM_CODE_DIR) not in sys.path:
        sys.path.insert(0, str(UPSTREAM_CODE_DIR))
    spec = importlib.util.spec_from_file_location(
        "agentif_upstream_evaluation_api", UPSTREAM_CODE_DIR / "1.evaluation_api.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def task_name_of(trial_dir: Path) -> str | None:
    config = trial_dir / "config.json"
    if config.is_file():
        with contextlib.suppress(ValueError, KeyError, TypeError):
            data = json.loads(config.read_text())
            path = data.get("task", {}).get("path") or data.get("task", {}).get("name")
            if path:
                return Path(path).name
    return None


def collect(job_dir: Path) -> dict:
    scored, errors = [], []
    for trial_dir in sorted(p for p in job_dir.iterdir() if p.is_dir()):
        if not (trial_dir / "result.json").exists() and not (trial_dir / "verifier").exists():
            continue
        result_file = trial_dir / "verifier" / "agentif_result.json"
        reward_file = trial_dir / "verifier" / "reward.json"
        record = json.loads(result_file.read_text(encoding="utf-8")) if result_file.exists() else None
        if record and record.get("status") == "scored" and reward_file.exists():
            scored.append(record)
        else:
            errors.append(
                {
                    "trial": trial_dir.name,
                    "task": (record or {}).get("task") or task_name_of(trial_dir),
                    "status": (record or {}).get("status", "no_verifier_result"),
                    "detail": (record or {}).get("detail"),
                }
            )
    return {"scored": scored, "errors": errors}


def summarize(job_dir: Path, expected: int = EXPECTED_TASKS) -> dict:
    data = collect(job_dir)
    scored = data["scored"]
    upstream = load_evaluation_module()
    with contextlib.redirect_stdout(io.StringIO()):
        report = upstream.compute_accuracy([r["result"] for r in scored]) if scored else None

    tasks = [r["task"] for r in scored]
    duplicates = sorted({t for t in tasks if tasks.count(t) > 1})
    rewards = [r["rewards"]["reward"] for r in scored]
    complete = len(scored) == expected and not data["errors"] and not duplicates
    return {
        "job_dir": str(job_dir),
        "expected_tasks": expected,
        "scored_tasks": len(scored),
        "errored_trials": data["errors"],
        "duplicate_tasks": duplicates,
        "complete": complete,
        # Official AgentIF numbers (upstream compute_accuracy over the pooled results).
        "official_pooled": None
        if report is None
        else {
            "CSR": report["CSR"],
            "ISR": report["ISR"],
            "by_constraint_presentation_type": report["by_constraint_presentation_type"],
            "by_constraint_type": report["by_constraint_type"],
            "meta_constraints": report["meta_constraints"],
            "failure_stats": report["failure_stats"],
        },
        # Harbor's own job metric: mean of per-task `reward` (task-level ISR) over scored trials.
        "harbor_task_mean_reward": sum(rewards) / len(rewards) if rewards else None,
        "tasks_without_scored_constraints": sum(1 for r in scored if not r["rewards"]["isr_applicable"]),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("job_dir", type=Path)
    parser.add_argument("--expected", type=int, default=EXPECTED_TASKS)
    parser.add_argument("--json", type=Path, default=None, help="also write the summary here")
    args = parser.parse_args()

    summary = summarize(args.job_dir, args.expected)
    if args.json:
        args.json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    official = summary["official_pooled"]
    status = "complete" if summary["complete"] else "INCOMPLETE - not an official AgentIF result"
    print(f"Job: {summary['job_dir']} ({status})")
    print(
        f"Scored tasks: {summary['scored_tasks']}/{summary['expected_tasks']}, "
        f"errored trials: {len(summary['errored_trials'])}"
    )
    if official:
        print(
            f"Official pooled CSR: {official['CSR']['accuracy']:.4f} "
            f"({official['CSR']['correct']}/{official['CSR']['total']})"
        )
        print(
            f"Official pooled ISR: {official['ISR']['accuracy']:.4f} "
            f"({official['ISR']['correct']}/{official['ISR']['total']})"
        )
        print(
            f"Harbor mean task reward (task-level ISR, all scored tasks): "
            f"{summary['harbor_task_mean_reward']:.4f}"
        )
    for err in summary["errored_trials"]:
        print(f"  error: {err['task'] or err['trial']}: {err['status']}")
    sys.exit(0 if summary["complete"] else 1)


if __name__ == "__main__":
    main()
