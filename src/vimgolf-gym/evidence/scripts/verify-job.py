"""Verify one Harbor job directory task by task, from each task's own artifacts.

Reads the reward file and grading report of every trial rather than the progress bar, prints a
per-task JSON array on stdout and a reconciliation on stderr, and exits non-zero if any
expectation fails.
"""
import json, pathlib, sys

job = pathlib.Path(sys.argv[1])
expected_tasks = int(sys.argv[2])

rows = []
for trial in sorted(p for p in job.iterdir() if p.is_dir()):
    reward_file = next(trial.rglob("reward.txt"), None)
    report_file = next(trial.rglob("grading_report.json"), None)
    report = json.loads(report_file.read_text()) if report_file else {}
    rows.append({
        "trial": trial.name,
        "task": trial.name.rsplit("__", 1)[0],
        "reward": float(reward_file.read_text().strip()) if reward_file else None,
        "outcome": report.get("outcome"),
        "isolation": report.get("isolation"),
        "keystroke_count": report.get("keystroke_count"),
        "max_keystrokes": report.get("max_keystrokes"),
        "replay_status": report.get("replay_status"),
    })

print(json.dumps(rows, indent=2))

log = sys.stderr
print(f"ASSERTIONS_DECLARED 7", file=log)
print(f"trials {len(rows)}", file=log)
print(f"reward_1 {sum(1 for r in rows if r['reward'] == 1.0)}", file=log)
print(f"outcome_solved {sum(1 for r in rows if r['outcome'] == 'solved')}", file=log)
print(f"isolation_verified {sum(1 for r in rows if r['isolation'] == 'verified')}", file=log)
print(f"replay_replayed {sum(1 for r in rows if r['replay_status'] == 'replayed')}", file=log)
def within_budget(row):
    # A missing count must not read as zero, which would make the budget check pass vacuously.
    return (isinstance(row["keystroke_count"], int) and isinstance(row["max_keystrokes"], int)
            and row["keystroke_count"] <= row["max_keystrokes"])


print(f"within_budget {sum(1 for r in rows if within_budget(r))}", file=log)
print(f"distinct_tasks {len({r['task'] for r in rows})}", file=log)

failures = []
if len(rows) != expected_tasks:
    failures.append(f"{len(rows)} trials, expected {expected_tasks}")
for field, want in (("reward", 1.0), ("outcome", "solved"), ("isolation", "verified"),
                    ("replay_status", "replayed")):
    bad = [r["trial"] for r in rows if r[field] != want]
    if bad:
        failures.append(f"{len(bad)} trial(s) with {field} != {want}, first {bad[0]}")
over_budget = [r["trial"] for r in rows if not within_budget(r)]
if over_budget:
    failures.append(f"{len(over_budget)} trial(s) without a keystroke count within budget, first {over_budget[0]}")
if len({r["task"] for r in rows}) != expected_tasks:
    failures.append("trials do not cover the expected number of distinct tasks")

print(f"ASSERTIONS_FAILED {len(failures)}", file=log)
for failure in failures:
    print(f"FAIL {failure}", file=log)
if failures:
    print("JOB VERIFICATION FAILED", file=log)
    sys.exit(1)
print("JOB VERIFICATION OK", file=log)
