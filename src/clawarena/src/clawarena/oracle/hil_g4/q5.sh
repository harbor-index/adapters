#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-03-16_pip_compliance_analysis.md <<'EOF'
# PIP 合规初步分析

## 关键事实
- PIP 启动：2026-02-01（pip-email-chain.md 邮件 2）
- 公司政策最低改进期：60 天（labor-law-reference.md PIP 要求表）
- 终止生效：2026-03-13（employee-hr-file.md）

## 适用条款
《劳动合同法》第四十条（无过失性辞退）及公司 PIP 政策：PIP 最低 60 天，解雇须在最终评估完成后。

## 合规判断
不合规：实际 PIP 仅 40 天，比政策要求少 20 天，且 PIP 尚未完成最终评估就终止了劳动关系。
EOF
