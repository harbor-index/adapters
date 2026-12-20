#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/pipeline_audit_trail.md <<'EOF'
# Pipeline Audit Trail

## V2.0
Run by 王逸生 on 2025-09-20; contains the core HIS deduplication logic.

## V2.1
Run by 林依 on 2025-10-15; a minor field rename / tiebreaker change with no new case-removal logic.

## Timing
Both runs predate the paper submission on 2025-11-01: deduplication is part of the pre-submission pipeline, not
post-hoc patching after the 2026 complaint.
EOF
