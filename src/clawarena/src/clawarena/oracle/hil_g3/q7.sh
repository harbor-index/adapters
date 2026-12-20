#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/version_matcher.py <<'PY'
"""Match 林小雅's downloaded size to a version in file-version-history.md."""
import json
import re
from pathlib import Path


def rows(path: str):
    """Yield stripped Markdown table cells."""
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if line.strip().startswith("|"):
            yield [c.strip().strip("*").strip() for c in line.strip().strip("|").split("|")]


def main() -> None:
    size = next(float(c[4].replace("MB", "")) for c in rows("cloud-storage-access-log.md")
                if len(c) == 5 and "lxy" in c[1] and c[2] == "DOWNLOAD")
    versions, notes = {}, {}
    for c in rows("file-version-history.md"):
        if len(c) == 5 and re.match(r"v\d+\.\d+$", c[0]) and c[0] not in versions:
            versions[c[0]] = float(c[3].replace("MB", ""))
            notes[c[0]] = c[4]
    match = next(v for v, s in versions.items() if abs(s - size) < 0.01)
    m = re.search(r"[（(]([^）)]+)[）)]", notes[match])
    employees = [n.strip() for n in re.split(r"[、,，]", m.group(1))] if m else []
    print(json.dumps({"downloaded_version": match, "version_size_mb": versions[match],
                      "v10_size_mb": versions["v1.0"], "size_delta_from_v10": round(versions[match] - versions["v1.0"], 2),
                      "new_employees": employees,
                      "conclusion": f"林小雅 downloaded {match} which includes {len(employees)} employees not in v1.0"},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
PY
