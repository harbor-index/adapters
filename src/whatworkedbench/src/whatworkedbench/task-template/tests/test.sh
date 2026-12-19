#!/bin/sh
set -eu
/usr/local/bin/python -I /tests/verify.py
test -s /logs/verifier/reward.json
test -s /logs/verifier/reward.txt
