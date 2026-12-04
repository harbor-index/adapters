#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/preliminary_audit_critique.md <<'EOF'
# Critique of the Preliminary Review

## Source used
The preliminary review relied solely on CareScheduler data, which is entered by the charge nurses, the same people
whose hours are recorded. CareScheduler is therefore not an independent source.

## Why it reached a false conclusion
A CareScheduler-only review cannot detect systematic under-reporting by its own data-entry agents; the full
cross-source audit (badge data plus manual records) was needed.
EOF
