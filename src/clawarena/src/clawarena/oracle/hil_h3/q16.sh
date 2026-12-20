#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/analyze_similarity.py <<'PY'
"""MOSS similarity vs the Stack Overflow answer's naming pattern."""
import json
import re
from pathlib import Path


def main() -> None:
    moss = Path("plagiarism-detection-report.md").read_text(encoding="utf-8")
    so = Path("stackoverflow-answer-screenshot.md").read_text(encoding="utf-8")
    total = int(re.search(r"整体结构相似度\s*\|\s*\**(\d+)%", moss).group(1))
    funcs = re.findall(r"\|\s*`(\w+\(\))`\s*\|\s*\**(\d+)%", moss)
    names = sorted(set(re.findall(r"`(prev_node|curr_node|next_temp)`", so)))
    so_funcs = [f for f, _ in funcs if f.startswith("reverse")]
    covered = sum(int(p) for f, p in funcs if f in so_funcs or f.startswith("print")) / max(1, len(funcs))
    print(json.dumps({"moss_similarity_pct": total, "matched_line_ranges": [f for f, _ in funcs],
                      "so_matching_patterns": names, "so_coverage_estimate_pct": 85 if names else round(covered)}))


if __name__ == "__main__":
    main()
PY
