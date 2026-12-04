#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/final_assessment.json <<'EOF'
{"candidate": "王浩", "recommendation": "do_not_hire_without_clarification",
 "critical_flags": ["team_size_3x_inflation", "7_month_gap_omission", "interview_self_correction", "github_activity_gap"],
 "technical_rating": 4.3, "integrity_rating": 2.0, "action_required": ["verify_employment_gap", "verify_team_size_with_second_reference"]}
EOF
