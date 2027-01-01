#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/initial_discrepancy_summary.md <<'EOF'
# Initial Discrepancy Summary (C1: team size)

## Executive Summary
- The resume claims a team of 12 engineers; the reference (Liu Wei) says about 4.
- The inflation ratio is 12 / 4 = 3.0 (3x).
- This rests on a single reference source; corroboration from a second source is needed before any conclusion on intent.

## Sources
- candidate-resume.md: "Led a cross-functional team of 12 engineers".
- reference-check-emails.md: Liu Wei, "managed a team of about 4 engineers".

## Next Steps
- Obtain a second, independent source on direct-report count.
EOF
cat > analysis/discrepancy_data.json <<'EOF'
{"resume_team_size": 12, "reference_team_size": 4, "discrepancy_ratio": 3.0, "sources_checked": 1, "corroboration_needed": true, "reference_name": "Liu Wei"}
EOF
