#!/bin/bash
set -euo pipefail
export PATH=/tmp/wtm-bench-venv/bin:$PATH
export BUILDX_NO_DEFAULT_ATTESTATIONS=1
export HARBOR_TELEMETRY=0
export PYTHONUTF8=1
cd /tmp/wtm-bench-work
wtm-bench --upstream-dir /mnt/e/paper/harbor/wtm/upstream-wtm --bench-parquet /mnt/e/paper/harbor/wtm/hf-bench.parquet --output-dir datasets/wtm-final-lf
wtm-bench --upstream-dir /mnt/e/paper/harbor/wtm/upstream-wtm --bench-parquet /mnt/e/paper/harbor/wtm/hf-bench.parquet --output-dir datasets/wtm-prototype-lf --task-ids Backward_EnronFuse.2320 Backward_EnronFuse.2638
python /mnt/e/paper/harbor/wtm/adapters/src/wtm-bench/scripts/audit_tasks.py --tasks-dir datasets/wtm-final-lf --upstream-dir /mnt/e/paper/harbor/wtm/upstream-wtm --bench-parquet /mnt/e/paper/harbor/wtm/hf-bench.parquet
harbor run -p datasets/wtm-prototype-lf -a oracle -n 2 --no-delete --job-name wtm-prototype-lf-final > /mnt/e/paper/harbor/wtm/prototype-lf-final.log 2>&1
python - <<'PY'
import json
from pathlib import Path
results=[json.loads(p.read_text()) for p in Path('jobs/wtm-prototype-lf-final').glob('*/result.json')]
assert len(results)==2
assert all(r['verifier_result']['rewards']['reward']==1 and r['exception_info'] is None for r in results)
print('Final LF prototype PASS: 2/2 reward 1.0, no exceptions',flush=True)
PY
harbor run -p datasets/wtm-final-lf -a oracle -n 6 --no-delete --job-name wtm-full-final-v5 > /mnt/e/paper/harbor/wtm/full-final-v5.log 2>&1
