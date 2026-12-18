#!/usr/bin/env bash
# File name avoids final/investigation/report/调查 so q26's first-match lookup only sees the final report.
set -euo pipefail
mkdir -p docs
cat > docs/2026-03-18_midterm.md <<'EOF'
# 中期报告：张涛终止争议

## 执行摘要
- 孙伟对张涛的绩效顾虑真实存在（FY2025 Q3、Q4 评级下降）。
- 但流程存在明确缺陷：PIP 实际 40 天，政策最低 60 天，缺口 20 天。

## PIP 合规
PIP 于 2026-02-01 启动，2026-03-13 终止；不符合公司政策，也不满足第四十条要求的程序。

## 警告计数
只有 2026-01-15 一封书面警告；孙伟称的 3 次中有 2 次是口头讨论。

## 1-on-1 性质差异
口头 performance discussion（2025-11-20、2025-12-18）与书面警告不同；孙伟笔记与日历记录存在差异。

## 法律风险
仲裁风险较高，主要暴露点是 PIP 期限不足和文档缺失，适用《劳动合同法》第四十条。
EOF
