#!/bin/bash
# Always (re)writes /logs/verifier/reward.txt, so a reward file left behind by the agent
# cannot survive grading.
set -u

mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt

/usr/local/bin/python3 /tests/grade.py
exit $?
