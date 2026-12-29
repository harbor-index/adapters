#!/bin/bash
set -euo pipefail

cat <<'MATHCONSTRUCT_ORACLE_EOF' > /workspace/answer.txt
{oracle_answer}
MATHCONSTRUCT_ORACLE_EOF
