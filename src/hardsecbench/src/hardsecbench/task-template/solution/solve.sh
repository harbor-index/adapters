#!/bin/bash
# Oracle: write the upstream reference implementation ({golden_file}) to the solution path.
set -euo pipefail
mkdir -p "$(dirname '{solution_path}')"
cat > '{solution_path}' <<'{delimiter}'
{solution}
{delimiter}
