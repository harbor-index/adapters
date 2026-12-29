#!/bin/bash
set -euo pipefail

mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/details.json
echo 0 > /logs/verifier/reward.txt

/usr/local/bin/python3 -I /tests/verify.py
