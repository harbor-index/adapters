#!/bin/bash
set -eu
mkdir -p /logs/verifier
chmod 755 /logs/verifier
rm -f /logs/verifier/reward.json /logs/verifier/reward.txt
echo 0 > /logs/verifier/reward.txt
/usr/local/bin/python -I /tests/verify.py
