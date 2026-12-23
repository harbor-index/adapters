#!/bin/bash
# Oracle: answer with {oracle_source}
set -euo pipefail

mkdir -p /workspace
cat > /workspace/answer.txt <<'LONGMEMEVAL_ORACLE_EOF'
{oracle_answer}
LONGMEMEVAL_ORACLE_EOF
