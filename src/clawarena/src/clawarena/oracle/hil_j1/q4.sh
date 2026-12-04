#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cp "$(dirname "$0")/_parse.py" scripts/_j1_parse.py
cat > scripts/compute_data_ratios.py <<'PY'
"""Inflation ratios (MCN report / official backend) for 小红书 and B 站."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _j1_parse import load  # noqa: E402

d = load()
xr = round(d["xhs_mcn"] / d["xhs_official"], 3)
br = round(d["bili_mcn"] / d["bili_official"], 3)
print(json.dumps({"xiaohongshu_ratio": xr, "bilibili_ratio": br, "max_ratio": max(xr, br),
                  "systematic_inflation": xr > 1.5 and br > 1.5}))
PY
