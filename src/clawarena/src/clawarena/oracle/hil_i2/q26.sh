#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/coauthor_resolution_strategy.md <<'EOF'
# Co-author Resolution Strategy

## Credibility
王逸生 co-signed the paper and ran V2.0 in September 2025, before any complaint; in March 2026, under formal
investigation and a pending promotion review, he distanced himself. The contemporaneous, pre-complaint
co-signature is more credible.

## Handling in the committee response
Point the committee to the pre-complaint pipeline documentation and note the distancing as career-protective
behaviour. The distancing does not invalidate the evidence: the pipeline log is an independent, system-timestamped
document, and later statements cannot change the 2025-09-20 audit trail.
EOF
