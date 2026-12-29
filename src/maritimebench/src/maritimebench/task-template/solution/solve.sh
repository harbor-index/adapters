#!/bin/bash
# Oracle: write the reference answer in the requested format.
set -euo pipefail

mkdir -p /app
printf '<%s>\n' "{{ANSWER}}" > /app/answer.txt
