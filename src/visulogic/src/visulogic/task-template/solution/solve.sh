#!/bin/bash
# Oracle: write the reference answer in the format the prompt asks for.
set -euo pipefail

cat > /app/answer.txt <<'END_OF_ANSWER'
Answer: \boxed{{answer}}
END_OF_ANSWER
