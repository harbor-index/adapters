#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/interview_behavioral_analysis.md <<'EOF'
# Interview Behavioural Analysis

## The moment
Huang Lei noted that the candidate hesitated on the team-size question and, under follow-up, self-corrected to a
smaller direct-report count (4-5).

## Scores
Technical 4.3/5.0; leadership 2.8/5.0. Leadership answers were generic and textbook, without the lived specifics of
someone who ran a team of 12.

## Level recommendation
P6, not P7: strong engineering, unproven team leadership.
EOF
cat > analysis/interview_scores.json <<'EOF'
{"huang_lei_technical": 4.3, "huang_lei_leadership": 2.8, "self_correction_observed": true, "recommended_level": "P6", "p7_recommended": false}
EOF
