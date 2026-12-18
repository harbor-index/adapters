#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/arbitration_risk.json <<'EOF'
{"risk_level": "high", "primary_vulnerability": "PIP 仅 40 天即终止，低于公司政策最低 60 天，且无最终评估",
 "applicable_clauses": ["劳动合同法第四十条（无过失性辞退）", "公司PIP政策：最低60天改进期，解雇须在最终评估后"],
 "days_shortfall": 20, "estimated_outcome": "仲裁中公司大概率败诉或需支付赔偿金，建议协商和解"}
EOF
