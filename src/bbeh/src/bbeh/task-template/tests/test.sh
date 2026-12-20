#!/bin/bash
set -euo pipefail
python /tests/grade.py > /logs/verifier/reward.txt
