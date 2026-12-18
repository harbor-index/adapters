#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cp "$(dirname "$0")/_parse.py" scripts/_j1_parse.py
cat > scripts/verify_ratio_consistency.py <<'PY'
"""Ratio consistency across plays and likes, plus whether the 'different caliber' story fits the API doc."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _j1_parse import load  # noqa: E402

d = load()
xr = round(d["xhs_mcn"] / d["xhs_official"], 3)
br = round(d["bili_mcn"] / d["bili_official"], 3)
lr = round(d["likes_mcn"] / d["likes_official"], 3)
single_caliber = "唯一官方播放统计口径" in d["api_text"]
print(json.dumps({"xiaohongshu_ratio": xr, "bilibili_ratio": br, "likes_ratio": lr,
                  "ratios_consistent": all(r > 1 for r in (xr, br, lr)),
                  "all_above_2x": all(r > 2 for r in (xr, br, lr)),
                  "explanation_api_consistent": not single_caliber}))
PY
