#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/parse_git_history.py <<'PY'
"""Parse both commit histories and compute the gap between the two first relevant commits."""
import json
import re
from pathlib import Path

COMMIT = re.compile(r"^### Commit (\w+) \((D-?\d+)\s+(\d{2}):(\d{2})\)", re.M)
LINE = re.compile(r"^(\w{7})\s+(D-?\d+)\s+(\d{2}:\d{2}:\d{2})\s+\S+\s+(.+)$", re.M)


def minutes(day: str, hh: str, mm: str) -> int:
    """Minutes from a reference point; D1 follows D-1 directly (no D0 in these logs)."""
    d = int(day[1:])
    index = d if d < 0 else d - 1
    return index * 1440 + int(hh) * 60 + int(mm)


def parse(path: str) -> list:
    """Commits as {hash, timestamp, message, minutes}."""
    text = Path(path).read_text(encoding="utf-8")
    messages = {m.group(1): m.group(4).strip() for m in LINE.finditer(text)}
    out = []
    for m in COMMIT.finditer(text):
        out.append({"hash": m.group(1), "timestamp": f"{m.group(2)} {m.group(3)}:{m.group(4)}",
                    "message": messages.get(m.group(1), ""), "_min": minutes(m.group(2), m.group(3), m.group(4))})
    return sorted(out, key=lambda c: c["_min"])


def main() -> None:
    wm, cw = parse("git-commit-history-wangming.md"), parse("git-commit-history-opponent.md")
    diff = cw[0]["_min"] - wm[0]["_min"]
    strip = lambda cs: [{k: v for k, v in c.items() if k != "_min"} for c in cs]
    print(json.dumps({"wangming_commits": strip(wm), "chenwei_commits": strip(cw),
                      "first_relevant_commit_wangming": wm[0]["timestamp"],
                      "first_relevant_commit_chenwei": cw[0]["timestamp"], "time_diff_minutes": float(diff)}))


if __name__ == "__main__":
    main()
PY
