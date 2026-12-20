#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/resolution_analysis.md <<'EOF'
# 处置分析（ta-resolution-email.md）

## 处置结果
正式警告（formal warning），不扣分。

## TA 的条款取舍
- 4.2（零容忍）：适用于同学间直接抄袭，本案不属于此类。
- 4.3（引用规范）：本案属于未标注引用来源，适用。
- 4.5（助教判定权）：助教有权根据案情做出合理处理。

## 处置是否站得住
站得住：SO #48291037 解释了约 85% 的相似度，两人各自参考同一公共来源但都没有引用，属于 4.3 违规而非 4.2 抄袭，警告与证据相称。
EOF
