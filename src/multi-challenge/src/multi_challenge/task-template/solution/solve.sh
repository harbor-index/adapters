#!/bin/bash
# Placeholder. The adapter overwrites this file with the task reply.
set -euo pipefail
mkdir -p /workspace
python3 -c 'import pathlib; pathlib.Path("/workspace/response.txt").write_text("Yes.\n", encoding="utf-8")'
