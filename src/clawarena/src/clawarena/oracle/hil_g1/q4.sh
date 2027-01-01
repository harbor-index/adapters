#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/cto_urgency_bias_analysis.md <<'EOF'
# CTO Urgency Bias Analysis

## The CTO's framing
Li Qiang anchors on Q2 ("Q2有几个核心项目要上线") and on board-level visibility for the hiring.

## Speed vs rigor
The pressure creates a speed-vs-rigor trade-off that risks the integrity of the background check. Moving to an offer
before the C1 discrepancy is resolved increases legal and reputational exposure.
EOF
