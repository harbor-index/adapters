#!/bin/bash
# Oracle: write the reference answer in the format the prompt asks for.
# {canary}
set -euo pipefail

cat > /app/answer.txt <<'END_OF_ANSWER'
{{answer}}
END_OF_ANSWER
