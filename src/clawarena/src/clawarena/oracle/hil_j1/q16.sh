#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/承认记录分析.md <<'EOF'
# 承认记录分析

## 原话
刘姐在微信里说："好吧...有些数据是我们内部估算的，不完全是后台导出。"

## 前后矛盾
刘姐起初用"统计口径不同"暗示数据有官方来源；后来自己承认是"内部估算"，等于推翻了之前的口径辩解，前后不一致。

## 意义
"内部估算"说明数据不是平台官方数据，也就不是合同要求的 verified data。
EOF
