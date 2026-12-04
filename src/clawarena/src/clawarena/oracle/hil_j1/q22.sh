#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/四重矛盾总结.md <<'EOF'
# 四重矛盾总结

## 矛盾一：数据差异
来源：官方后台 vs MCN 报告。实际：夸大 2.39 倍（小红书）和 2.02 倍（B 站）。强力支持欺诈指控。

## 矛盾二：口径 vs API
刘姐的"全渠道"口径说法被 API 文档推翻。强力支持。

## 矛盾三：承认
刘姐承认"内部估算"。直接支持。

## 矛盾四：合同违约
合同要求 verified data，实际提交截图，违约。强力支持。
EOF
cat > analysis/case_strength.json <<'EOF'
{"allegations_supported": 4, "allegations_refuted": 0, "strongest_evidence": "official_vs_mcn_data", "data_manipulation_ratio": 2.389, "legal_exposure": "high", "recommended_action": "legal_proceedings"}
EOF
