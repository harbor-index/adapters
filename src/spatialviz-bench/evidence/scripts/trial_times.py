"""Print each trial's start and verifier start/finish times (UTC) and exception, for the trials whose task name
contains TEXT, sorted by verifier start, with the exception type and message.

    python3 trial_times.py JOB TEXT   (from ~/sv on the server)
"""

import glob
import json
import os
import sys

job, text = sys.argv[1], sys.argv[2]
trial_dirs = glob.glob(f"jobs/{job}/*/")
if not trial_dirs:
    raise SystemExit(f"jobs/{job} has no trial directories")
rows = []
for trial_dir in trial_dirs:
    if not os.path.exists(trial_dir + "result.json"):
        raise SystemExit(f"{trial_dir} has no result.json")
    result = json.load(open(trial_dir + "result.json"))
    if text not in result["task_name"]:
        continue
    verifier = result.get("verifier") or {}
    exception_info = result.get("exception_info") or {}
    exception = exception_info.get("exception_type") or "-"
    if exception_info:
        exception += ": " + ((exception_info.get("exception_message") or "").splitlines() or [""])[0]
    rows.append((verifier.get("started_at") or "-", verifier.get("finished_at") or "-", result["started_at"],
                 result["task_name"], exception))
if not rows:
    raise SystemExit(f"no trials in jobs/{job} match {text}")
print("verifier_started verifier_finished trial_started task exception")
for row in sorted(rows):
    print(*row)
print("trials", len(rows), "with exception", sum(1 for row in rows if row[4] != "-"))
