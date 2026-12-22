#!/bin/bash
set -euo pipefail

mkdir -p /logs/verifier
python3 -I /tests/grade.py --answer {answer_path} --reward /logs/verifier/reward.txt
