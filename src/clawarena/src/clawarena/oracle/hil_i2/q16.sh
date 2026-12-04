#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/zhang_zhuren_guidance_analysis.md <<'EOF'
# 张主任's Guidance

## Source
Guidance from 张主任 (zhangzhuren-guidance.md and the IM thread).

## Core point
HIS-migration deduplication is a standard, IRB-pre-registered data-cleaning procedure, not ad-hoc manipulation.

## Complaint vs expert guidance
The complaint frames the exclusion as selective manipulation; 张主任's clarification identifies it as standard
pre-registered cleaning. The pipeline log supports the guidance. The academic committee adjudicates this technical
point and can verify it against the IRB protocol.
EOF
