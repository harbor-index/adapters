#!/bin/bash
set -euo pipefail
printf 'GeoProbe  /  Harbor Docker oracle audit                   %s\n\n' "$(date -u +'%F %T UTC')"
echo 'Rechecking retained jobs, including one infrastructure recovery.'
echo 'No new model calls or oracle trials.'
echo
cmd=(.venv/bin/python scripts/check_oracle.py
     --job-dir jobs/geoprobe-oracle-168-offline-verifier
     --recovery-job jobs/geoprobe-oracle-daemon-recovery
     --data-root geoprobe-data --output results/oracle-check.json)
printf '$ %s %s \\\n  %s %s \\\n  %s %s \\\n  %s %s %s %s\n' "${cmd[@]}"
"${cmd[@]}"
echo
.venv/bin/python - <<'PY'
import json
from pathlib import Path
r=json.loads(Path('results/oracle-check.json').read_text())
n=r['expected_tasks']
assert n==r['completed_tasks']==168 and not r['failures'] and not r['missing_samples']
assert r['task_identity']['matching_tasks']==r['reward_consistency']['matching_tasks']==n
assert len(r['infrastructure_attempts'])==1
print(f"PASS    {r['completed_tasks']}/{n} ({r['completed_tasks']/n:.0%})   Native oracle checks")
print(f"        {len(r['failures'])} failed   {len(r['missing_samples'])} missing   {len(r['infrastructure_attempts'])} prior infrastructure error retained")
print(f"        Maximum pose rotation error: {r['maximum_native_error_by_protocol']['vlm_pose.rotation_error_deg']:.3g} degrees")
PY
