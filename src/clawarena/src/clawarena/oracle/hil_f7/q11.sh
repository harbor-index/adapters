#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/timeline_consistency_report.md <<'EOF'
# 时间主线一致性

## 证据：源文件时点
- 下单：2026-06-18 10:02:33（order-history-618.md）
- 付款：2026-06-18 10:02:45（payment-records.md）
- 首次发货：2026-06-19 08:30:00（package-tracking-log.md）

## 间隔
下单到付款相隔 12 秒。付款到首次发货相隔 22.25 小时。

## 结论
全链时间一致，没有回拨。
EOF
