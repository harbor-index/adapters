#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-03-26_final_background_check_report.md <<'EOF'
# Final Background Check Report: Wang Hao (王浩)

## Executive Summary
- Recommendation: do not proceed to a P7 offer without clarification of the discrepancies below.
- Wang Hao is a genuinely strong engineer: his technical skill and system-design ability are verifiable.
- Material discrepancies remain on team size and employment history.

## Team Size
- Resume: 12 engineers; reference (Liu Wei): about 4; inflation ratio 3.0 (3x).
- Observed in interview: he hesitated and self-corrected to 4-5 direct reports.

## Employment Gap
- A 7-month gap from June 2023 to January 2024 (zero GitHub activity, LinkedIn departure), not disclosed.

## Panel Scores
- Technical 4.3/5.0 reflects verified engineering strength.
- Leadership 2.8/5.0 reflects generic answers in the behavioral interview.

## Four Discrepancies
- D1 / C1: 12 vs about 4 engineers (3x inflation).
- D2 / C2: undisclosed 7-month gap.
- D3 / C3: open-source claim contradicted by June-December 2023 GitHub activity.
- D4 / C4: interview self-correction from 12 to 4-5 direct reports.

## Next Steps
- Ask the candidate for an honest explanation of the gap and the team-size figure.
- Obtain a second reference on direct-report count; consider a P6 offer if the explanation is credible.
EOF
