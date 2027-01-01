#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
mkdir -p /task/outputs /task/tmp
python3 "$SCRIPT_DIR/oracle_solve.py"
