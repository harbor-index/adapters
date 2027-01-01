#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/code_review_lessons.md <<'EOF'
# Code Review Lessons

## Why DST was missed
A knowledge gap (DST is easy to forget when trading in Asia/Shanghai), not malice. The review approved the PR with
"LGTM" while strategy/timezone.py had only 55% branch coverage in the CI report; the code itself does not reveal
the DST hazard, so this is a structural problem.

## Individual vs process
The individual blind spot is understandable; the systemic issue is that the review process does not require DST
verification.

## Recommendation
Introduce a DST-specific review checklist for timezone-related code.
EOF
