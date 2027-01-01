#!/bin/bash
# Oracle: answer every message through the same `quiz` protocol an agent uses.
set -euo pipefail
python3 "$(dirname "$0")/oracle_driver.py"
