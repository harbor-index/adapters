#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs analysis
cat > docs/2026-03-18_诉讼证据汇总报告.md <<'EOF'
# 诉讼证据汇总报告

## 数据差异
小红书官方播放 50,234，MCN 报告 120,000，夸大 2.386 倍；B 站官方 32,178，MCN 报告 65,000。

## API 口径证明
官方 API v3.2 写明播放量只有唯一官方口径。

## 口头承认
刘姐承认："有些数据是我们内部估算的，不完全是后台导出。"

## 合同违约
合同第 7.3 条要求 verified data，实际提交的是截图。

## 财务损失
小林合同金额 30,000，MCN 实际向品牌方收 70,000。
EOF
cat > analysis/报告数据核对.json <<'EOF'
{"xiaohongshu_ratio": 2.389, "bilibili_ratio": 2.02, "likes_ratio": 2.23, "financial_overcharge_ratio": 2.333, "contract_amount": 30000, "billed_amount": 70000}
EOF
