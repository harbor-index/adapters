#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/互动数据比率分析.md <<'EOF'
# 互动数据比率分析

## 点赞与收藏
- 点赞：官方 3,812，MCN 8,500，夸大 2.23 倍。
- 收藏：官方 1,423，MCN 3,200，夸大 2.25 倍。

## 综合互动率
官方互动率 3.7%，MCN 报告 9.3%，约 2.51 倍，比播放量夸得还猛。
EOF
