#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/legal_risk_assessment.json <<'EOF'
{"risk_level": "high", "applicable_clause": "劳动合同法第四十条；公司PIP政策（最低60天）", "days_shortfall": 20,
 "documentation_gaps": ["只有 1 封正式书面警告（孙伟称 3 封）", "PIP 文件缺员工签字", "Week 4 check-in 缺失", "未做 PIP 最终评估"],
 "recommendation": "与张涛协商和解，同时补强 PIP 流程管控"}
EOF
