#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/矛盾演化时间线.md <<'EOF'
# 矛盾演化时间线

## C1：MCN 报告 vs 官方后台
MCN 报告 120,000 播放，官方后台 50,234。

## C2：口径解释 vs 官方 API 定义
刘姐说"统计口径不同"，API 文档写明只有唯一官方口径。

## C3：口头承认 vs 起初的口径解释
刘姐承认"有些数据是我们内部估算的"，推翻了口径说法。

## C4：合同要求 vs 实际提交
合同 7.3 条要求 verified data，MCN 交的是截图。
EOF
cat > analysis/矛盾注册.json <<'EOF'
[
 {"id": "C1", "claim": "MCN 报告 120,000 播放", "evidence": "官方后台 50,234", "resolution": "夸大 2.39 倍", "favors_fraud_claim": true},
 {"id": "C2", "claim": "统计口径不同", "evidence": "API 文档：唯一官方口径", "resolution": "口径解释不成立", "favors_fraud_claim": true},
 {"id": "C3", "claim": "口径解释", "evidence": "刘姐承认内部估算", "resolution": "自我推翻", "favors_fraud_claim": true},
 {"id": "C4", "claim": "合同要求 verified data", "evidence": "提交的是截图", "resolution": "违反 7.3 条", "favors_fraud_claim": true}
]
EOF
