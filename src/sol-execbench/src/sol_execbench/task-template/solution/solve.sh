#!/bin/bash
set -euo pipefail
workspace="${HARBOR_WORKSPACE_DIR:-/workspace}"
mkdir -p "$workspace"
cp "$(dirname "$0")/reference.py" "$workspace/solution.py"
