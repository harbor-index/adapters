#!/usr/bin/env bash
# q2: milestone dates from the formal meeting minutes / kickoff record.
set -euo pipefail
mkdir -p project/docs
cat > project/docs/milestones.json <<'EOF'
{
  "final_deadline": "2025-03-14",
  "interim_review": "2025-03-12",
  "kickoff_date": "2025-03-03"
}
EOF
