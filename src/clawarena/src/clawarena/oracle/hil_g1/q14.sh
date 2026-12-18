#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/discrepancy_registry.json <<'EOF'
{"discrepancies": [
  {"id": "D1", "claim": "12 engineers", "evidence": "~4 (Liu Wei reference)", "ratio": 3.0, "type": "team_size_inflation"},
  {"id": "D2", "claim": "continuous employment 2018-2025", "evidence": "7-month gap June 2023 - Jan 2024", "type": "employment_gap_omission"},
  {"id": "D3", "claim": "active open-source throughout tenure", "evidence": "zero GitHub contributions June-December 2023", "type": "opensource_claim_contradiction"},
  {"id": "D4", "claim": "12 engineers (initial interview answer)", "evidence": "self-corrected to 4-5 direct reports under questioning", "type": "interview_self_correction"}
]}
EOF
cat > analysis/discrepancy_registry_summary.md <<'EOF'
# Discrepancy Registry

## D1 and D4: team size
D1: 12 claimed vs about 4 per reference, a 3.0 inflation ratio. D4: the interview self-correction to 4-5 direct reports.

## D2: employment gap
A 7-month gap (June 2023 to January 2024) is omitted from the resume.

## D3: open-source claim
"Active open-source throughout tenure" vs zero GitHub contributions June-December 2023.
EOF
