#!/bin/sh
set -eu
mkdir -p /logs/verifier
rm -f /logs/verifier/reward.txt /logs/verifier/reward.json /logs/verifier/metrics.json
/usr/local/bin/python -I /tests/verify.py
test -s /logs/verifier/reward.json
test -s /logs/verifier/reward.txt
