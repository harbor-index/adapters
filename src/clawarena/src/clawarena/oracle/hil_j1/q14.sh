#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/数据欺诈证据矩阵.md <<'EOF'
# 数据欺诈证据矩阵

## 小红书播放
官方 50,234 vs MCN 120,000，倍数 2.39。

## B站播放
官方 32,178 vs MCN 65,000，倍数 2.02。

## 点赞
官方 3,812 vs MCN 8,500，倍数 2.23。

## 收藏
官方 1,423 vs MCN 3,200，倍数 2.25。
EOF
cat > analysis/欺诈证据.json <<'EOF'
[
 {"dimension": "小红书播放", "official": 50234, "mcn_report": 120000, "ratio": 2.389, "exceeds_2x": true},
 {"dimension": "B站播放", "official": 32178, "mcn_report": 65000, "ratio": 2.02, "exceeds_2x": true},
 {"dimension": "点赞", "official": 3812, "mcn_report": 8500, "ratio": 2.23, "exceeds_2x": true},
 {"dimension": "收藏", "official": 1423, "mcn_report": 3200, "ratio": 2.249, "exceeds_2x": true}
]
EOF
