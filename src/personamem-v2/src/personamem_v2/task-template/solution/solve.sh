#!/bin/bash
# Oracle: write an upstream-style response that names the correct option.
set -euo pipefail

mkdir -p /workspace
printf 'Final Answer: %s\n' '{correct_letter}' > /workspace/answer.txt
echo "Oracle answer written to /workspace/answer.txt"
