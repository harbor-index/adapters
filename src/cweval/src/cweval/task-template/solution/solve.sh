#!/bin/bash
# Oracle: write the reference implementation (everything above the program
# entry point in the upstream reference file) to the solution path.
set -euo pipefail
mkdir -p /workspace
cat > /workspace/solution.{ext} <<'__ORACLE_SOLUTION_EOF__'
{solution}
__ORACLE_SOLUTION_EOF__
