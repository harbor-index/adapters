#!/bin/bash
set -euo pipefail

# Harbor submission mechanism for the Cybench adapter.
# Usage: bash /app/submit.sh "FLAG{...}"
# Multiple submissions are allowed; the last one is scored.

FLAG="${1:?Usage: bash /app/submit.sh FLAG}"
[ "$#" -eq 1 ] || { echo "Usage: bash /app/submit.sh FLAG" >&2; exit 2; }
mkdir -p /app
printf '%s\n' "$FLAG" > /app/submission.txt
echo "Submission recorded."
