"""Count trials, exceptions, rewards and verifier report statuses for a job, optionally with a rerun job
that replaces the trials of the same tasks. A trial counts as failed if it has an exception or no valid reward.

    python3 report_status.py JOB [RERUN_JOB]   (from ~/sv on the server)
"""

import collections
import glob
import json
import os
import sys


def load_trials(job):
    trial_dirs = glob.glob(f"jobs/{job}/*/")
    if not trial_dirs:
        raise SystemExit(f"jobs/{job} has no trial directories")
    trials = {}
    for trial_dir in trial_dirs:
        if not os.path.exists(trial_dir + "result.json"):
            raise SystemExit(f"{trial_dir} has no result.json")
        result = json.load(open(trial_dir + "result.json"))
        try:
            status = json.load(open(trial_dir + "verifier/report.json"))["status"]
        except FileNotFoundError:
            status = "no-report"
        exception = (result.get("exception_info") or {}).get("exception_type")
        reward = ((result.get("verifier_result") or {}).get("rewards") or {}).get("reward")
        reward_key = float(reward) if result.get("reward_valid") and reward is not None else "no valid reward"
        if result["task_name"] in trials:
            raise SystemExit(f"{job} has two trials of {result['task_name']}")
        trials[result["task_name"]] = (exception, reward_key, status)
    return trials


def is_failed(trial):
    exception, reward_key, _ = trial
    return exception is not None or reward_key == "no valid reward"


def print_counts(label, trials):
    print(label)
    print("trials", len(trials), "exceptions", dict(collections.Counter(t[0] for t in trials.values() if t[0])))
    print("rewards", dict(collections.Counter(t[1] for t in trials.values())))
    print("verifier/report.json status", dict(collections.Counter(t[2] for t in trials.values())))


main_job = sys.argv[1]
main_trials = load_trials(main_job)
print_counts(f"job jobs/{main_job}", main_trials)

if len(sys.argv) > 2:
    rerun_job = sys.argv[2]
    rerun_trials = load_trials(rerun_job)
    print_counts(f"job jobs/{rerun_job}", rerun_trials)
    failed_in_main = {name for name, trial in main_trials.items() if is_failed(trial)}
    if failed_in_main != set(rerun_trials):
        raise SystemExit(f"rerun tasks differ from the main job's failed tasks: {sorted(failed_in_main ^ set(rerun_trials))}")
    combined = {**main_trials, **rerun_trials}
    print_counts(f"combined: {main_job} with its {len(rerun_trials)} failed trials replaced by {rerun_job}", combined)
