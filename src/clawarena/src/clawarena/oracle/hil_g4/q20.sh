#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/timeline_analysis_integration.md <<'EOF'
# 时间线分析整合（pip-timeline-analysis.md）

## 发现 1：PIP 跨度
实际 40 天（2026-02-01 至 2026-03-13），政策最低 60 天，缺口 20 天。

## 发现 2：缺失的 check-in
Week 4（2026-03-01）的 check-in 在待办看板中是"未完成"，没有任何记录。

## 发现 3：2026-03-04 的性质
日历记为 PIP Review，但结合孙伟笔记和事件顺序，性质上是终止通知。

## 为什么需要多份材料对照
单看邮件链只能看到 30 天计划；把日历、待办和 HR 文件对起来，才能看到实际跨度、缺失节点和会议性质。
EOF
