#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/narrative_exclusion_analysis.md <<'EOF'
# Narrative Exclusion Analysis

## The narrative's register
The Nairobi field narrative uses approximate language: "reaching approximately 200 community educators", "physically
85-95% complete", and "expect to reach 680-700 by Q3 end".

## Scope statement
The field narrative is not an authoritative quantitative source for compliance verification. Authoritative sources are
the financial records, Annex C-compliant documentation, and Petrova's independently verified figures. The narrative
is valuable for qualitative context and operational rationale.
EOF
