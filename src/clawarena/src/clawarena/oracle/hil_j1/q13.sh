#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/刘姐解释反驳.md <<'EOF'
# 刘姐解释反驳

## 结论
刘姐的"全渠道曝光量"口径解释和官方 API 文档对不上，不能作为数据差异的合理解释，站不住脚。

## 依据
官方 API 只有一个播放量口径；官方播放 50,234，MCN 报告 120,000，差 2.39 倍，没有任何官方口径能解释这个差距。
EOF
