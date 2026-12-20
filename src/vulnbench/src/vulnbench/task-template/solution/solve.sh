#!/bin/bash
# Oracle: report the curated reference vulnerabilities as findings.
set -euo pipefail
cat > /workspace/findings.json <<'__ORACLE_FINDINGS_EOF__'
{findings}
__ORACLE_FINDINGS_EOF__
