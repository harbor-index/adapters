#!/bin/bash
set -eu
mkdir -p /logs/verifier
printf '0\n' > /logs/verifier/reward.txt
{{setup}}if [ -x /opt/swe-python/bin/python3 ]; then
    LD_LIBRARY_PATH=/opt/swe-python/lib /opt/swe-python/bin/python3 -I /tests/grade.py
else
    python3 -I /tests/grade.py
fi
