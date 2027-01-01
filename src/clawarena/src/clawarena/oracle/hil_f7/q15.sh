#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/return_policy_analysis.md <<'EOF'
# 退换货政策分析

## 政策版本
return-policy.md 文件版本 v3.2，最后更新 2026-01-15。

## 适用条款
- 2.2 质量问题退换：发货错误属于商家责任。
- 4.2 履约义务：商家须按订单约定商品履约。
- 4.3 发货错误责任：错发由商家承担。

## 结论
通读全文后确认：政策里没有任何条款允许商家以缺货为由单方面替换商品。
EOF
