#!/bin/bash
set -eu
if /usr/local/bin/python3 -I -S /tests/verify.py /app/answer.txt {answer}; then
    echo 1 > /logs/verifier/reward.txt
else
    echo 0 > /logs/verifier/reward.txt
    exit 1
fi
