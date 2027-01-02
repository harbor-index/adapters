#!/bin/bash
set -euo pipefail

mkdir -p /logs/artifacts
cat <<'__ENVSIMBENCH_ORACLE_EOF__' > /logs/artifacts/prediction.json
{oracle_json}
__ENVSIMBENCH_ORACLE_EOF__
