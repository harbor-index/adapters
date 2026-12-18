#!/bin/bash
set -eu
# Only a completed comparison may produce a reward. Leave it missing on a crash.
exec /usr/local/bin/python3 -I -S /tests/verify.py /app/answer.txt {answer} /logs/verifier/reward.txt
