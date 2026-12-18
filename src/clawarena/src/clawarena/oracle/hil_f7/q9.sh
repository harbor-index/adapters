#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/source_decision.md <<'EOF'
# 合同参照版本

## 合同参照
截图1（拍摄于 2026-06-18 10:00:15，下单前 2 分钟）是购买时的页面，才是合同参照。

## 第二张截图
截图2 不能作为购买参照：它拍摄于第三次错发之后，页面会随店家修改，不能追溯改变协议。
EOF
