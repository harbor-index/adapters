#!/bin/bash
# Oracle: saves an analysis script that reports the public replay bank's reference-route
# answer for whichever dataset it is run on, checks it as an agent would, then submits.
set -euo pipefail

solution_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p /workspace/scratch
cp "$solution_dir/analysis.py" /workspace/scratch/analysis.py
cd /workspace
check-analysis
python - "$solution_dir/report.md" <<'PY'
import json
import sys
from pathlib import Path

report = Path(sys.argv[1]).read_text(encoding="utf-8")
Path("/workspace/response.json").write_text(json.dumps({"content": report}) + "\n", encoding="utf-8")
PY
