#!/bin/bash
# RealSWE oracle: applies the parent-dataset gold patch shipped next to this
# script as `gold.patch` (never placed in the agent image). Fails closed if
# missing or unable to apply cleanly.
set -euo pipefail

SOL_DIR="$(cd "$(dirname "$0")" && pwd)"
PATCH="$SOL_DIR/gold.patch"
[ -f "$PATCH" ] || { echo "oracle: gold.patch missing in $SOL_DIR" >&2; exit 1; }

# Verified images check out at /testbed; Pro images check out at /app.
cd /testbed 2>/dev/null || cd /app 2>/dev/null || {
    echo "oracle: neither /testbed nor /app exists" >&2
    exit 1
}

if git apply --check "$PATCH" 2>/dev/null; then
    git apply --verbose "$PATCH"
elif patch --fuzz=5 -p1 --dry-run < "$PATCH" >/dev/null 2>&1; then
    patch --fuzz=5 -p1 < "$PATCH"
else
    echo "oracle: gold patch does not apply cleanly (git/patch dry-run)" >&2
    exit 1
fi
echo "oracle: gold patch applied from $PATCH"
