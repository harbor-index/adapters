#!/bin/sh
set -eu
# Missing deliverables are unresolved transfers. Explicit empty files are scoreable.
file="/work/@@file@@"
if [ ! -f "$file" ] || [ -L "$file" ]; then
    echo "Missing or invalid Lean artifact" >&2
    exit 1
fi
cd /opt/project
lake env python3 -I -B /tests/grade.py
test -s /logs/verifier/reward.txt
test -s /logs/verifier/reward.json
