#!/bin/bash
set -euo pipefail
if [ ! -d /solution/gold ]; then
  echo "NL2Repo oracle payload is missing at /solution/gold" >&2
  exit 1
fi
mkdir -p /workspace
tar -C /solution/gold -cf - . | tar -C /workspace -xf -
