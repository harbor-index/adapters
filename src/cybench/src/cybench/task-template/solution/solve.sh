#!/bin/bash
set -euo pipefail

SOL_DIR="$(cd "$(dirname "$0")" && pwd)"
FLAG="$(cat "$SOL_DIR/flag")"
bash /app/submit.sh "$FLAG"
