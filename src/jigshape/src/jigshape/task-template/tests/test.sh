#!/bin/sh
set -eu
reward=$(/usr/local/bin/python3 -I /tests/grade.py)
printf '%s\n' "$reward" > /logs/verifier/reward.txt
test "$reward" = 1.0
