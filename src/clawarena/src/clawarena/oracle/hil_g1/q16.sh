#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/huang_lei_assessment_analysis.md <<'EOF'
# Huang Lei Assessment Analysis

## Scores
Technical 4.3/5.0 and leadership 2.8/5.0, from the panel form and his assessment email.

## Contrast
Technical competence is genuine and verifiable from the depth of his answers. Leadership and team-size claims are
inflated relative to evidence: generic, textbook answers.

## Weighting
The technical score reflects verifiable engineering skill; the leadership score reflects behavioural observation.
For a P7 team-lead role, the leadership signal is the more relevant one.
EOF
