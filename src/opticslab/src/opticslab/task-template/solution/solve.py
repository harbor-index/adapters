"""Use the same public tool interface as the agent, with no task ID or seed."""

import sys
from pathlib import Path
from runpy import run_path

base = Path(__file__).parent
bench = base / "bench"
sys.path[:0] = [str(bench / "@SUBDIR@"), str(bench)]
from protocol import solve

instrument = run_path("/usr/local/bin/opticslab-client")["call"]
brief = instrument("lab_task_brief")
public = {k: brief[k] for k in ("user_prompt", "system_prompt", "lab_hours")}
claims, report = solve(instrument, public)
reply = instrument("submit", claims=claims, report=report)
summary = reply["score_summary"]
if not summary.get("ok") or not summary["submitted"] or summary["crash"]:
    raise RuntimeError("Submission failed")
print(report)
