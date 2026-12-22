#!/bin/bash
set -euo pipefail
if [ -f /solution/offline_oracle.py ]; then
    cp /solution/offline_oracle.py /app/solution.py
else
    cp /solution/solution.py /app/solution.py
fi
