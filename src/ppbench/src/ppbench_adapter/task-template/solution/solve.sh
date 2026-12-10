#!/bin/sh
set -eu
cat > /app/answer.md <<'PPBENCH_ANSWER'
```json
${moves}
```
PPBENCH_ANSWER
