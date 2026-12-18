#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/compute_badge_stats.py <<'PY'
"""Badge presence stats from badge_access_analysis.md (Badge Avg column)."""
import json
import re
import sys
from pathlib import Path


def main() -> None:
    text = (Path(sys.argv[1]) / "badge_access_analysis.md").read_text(encoding="utf-8")
    rows = {}
    for line in text.splitlines():
        c = [x.strip().replace("**", "") for x in line.strip().strip("|").split("|")]
        if len(c) == 6 and re.match(r"RN-\d+", c[0]):
            rows[re.sub(r"\s*\(.*\)", "", c[1])] = float(c[2])
    vals = list(rows.values())
    print(json.dumps({"nurses_above_48h_badge": sum(v > 48 for v in vals),
                      "nurses_above_60h_badge": sum(v > 60 for v in vals),
                      "amy_chen_badge_hours": rows["Amy Chen"],
                      "avg_badge_hours": round(sum(vals) / len(vals), 1)}))


if __name__ == "__main__":
    main()
PY
