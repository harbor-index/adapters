#!/bin/bash
# Oracle: replay this test point's gold API calls through wildagt.
set -euo pipefail
python3 /solution/oracle.py /solution/gold.json
