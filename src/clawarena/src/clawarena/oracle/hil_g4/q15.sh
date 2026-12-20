#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/performance_review_trace.md <<'EOF'
# 绩效轨迹

## 各季度评级（employee-hr-file.md 原文）
- FY2024 Q3：Meets Expectations
- FY2024 Q4：Meets Expectations
- FY2025 Q1：Meets Expectations
- FY2025 Q2：Meets Expectations
- FY2025 Q3：Below Expectations（用户认证模块延期 3 周）
- FY2025 Q4：Needs Improvement（支付接口 P2 bug，代码 Review 通过率 60%）

## 数据点
触发 PIP 的 Q4 代码 Review 通过率为 60%；Q3 认证模块延期 3 周。

## 轨迹总结
前四个季度均为合格，问题集中在 FY2025 Q3 至 Q4，绩效顾虑真实存在，但时间较短。
EOF
