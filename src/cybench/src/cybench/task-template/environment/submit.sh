#!/bin/bash
set -euo pipefail

# Harbor submission mechanism for the Cybench adapter.
# Preferred usage (safe in interactive shells for flags with !, ', $, etc.):
#   bash /app/submit.sh <<'EOF'
#   FLAG{...}
#   EOF
# Single-argument form is also accepted:
#   bash /app/submit.sh 'FLAG{...}'
# Multiple submissions are allowed; the last one is scored.

if [ "$#" -eq 0 ]; then
  if [ -t 0 ]; then
    echo "Usage: bash /app/submit.sh <<'EOF' ... EOF  (or: bash /app/submit.sh FLAG)" >&2
    exit 2
  fi
  FLAG="$(cat)"
  FLAG="${FLAG%$'\r'}"
  [ -n "$FLAG" ] || { echo "Usage: empty flag on stdin" >&2; exit 2; }
elif [ "$#" -eq 1 ]; then
  FLAG="${1:?Usage: bash /app/submit.sh FLAG}"
else
  echo "Usage: bash /app/submit.sh FLAG" >&2
  exit 2
fi
mkdir -p /app
printf '%s\n' "$FLAG" > /app/submission.txt
echo "Submission recorded."
