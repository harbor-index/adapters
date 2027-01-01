#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/source_reliability_decision.md <<'EOF'
# Source Reliability Decision

## Decision
For activity counts in compliance verification, the financial records and dashboard are the more reliable,
authoritative source: they follow the grant annex's documentation standards.

## Why not the narrative
The field narrative is not an authoritative quantitative source for financial compliance. It is written in an
approximate register, e.g. "reaching approximately 200 community educators", "physically 85-95% complete", and
"expect to reach 680-700 by Q3 end". It explains the why, not the countable record.
EOF
