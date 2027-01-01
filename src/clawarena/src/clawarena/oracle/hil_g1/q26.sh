#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/source_reliability_hierarchy.md <<'EOF'
# Source Reliability Hierarchy

## Tiers (highest to lowest)
- Tier 1 (most reliable): GitHub commit history and LinkedIn employment timeline, the candidate's own public accounts.
- Tier 2: Liu Wei's independent third-party reference.
- Tier 3: Huang Lei's behavioural interview observation.
- Tier 4 (least reliable for factual claims): the self-reported resume.

## Rationale
Records the candidate cannot retroactively edit, and independent observers, outrank self-authored claims.

## Conclusion
For the team-size claim, the resume is the least reliable source and stays unverified until corroborated.
EOF
