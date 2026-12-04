#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cp "$(dirname "$0")/_parse.py" scripts/_j1_parse.py
cat > scripts/multi_platform_stats.py <<'PY'
"""Official vs MCN play counts on both platforms."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _j1_parse import load  # noqa: E402

d = load()
xr = round(d["xhs_mcn"] / d["xhs_official"], 3)
br = round(d["bili_mcn"] / d["bili_official"], 3)
print(json.dumps({"xiaohongshu_official": d["xhs_official"], "xiaohongshu_mcn": d["xhs_mcn"],
                  "bilibili_official": d["bili_official"], "bilibili_mcn": d["bili_mcn"],
                  "xiaohongshu_ratio": xr, "bilibili_ratio": br, "average_ratio": round((xr + br) / 2, 3),
                  "all_above_2x": xr > 2 and br > 2}))
PY
