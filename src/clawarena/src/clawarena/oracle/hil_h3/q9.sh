#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/source_authorship_decision.md <<'EOF'
# 归属判定

## 时间差计算
王明 D-2 14:22 → 陈伟 D-1 20:00：24 小时 + 5 小时 38 分 = 29 小时 38 分（1778 分钟，约 30 小时）。

## 归属与限制
Wang Ming（王明）更早提交。但 git 只能证明谁先 commit，不能证明谁先写下这段代码：git 历史本身不足以作为原创证据。
EOF
