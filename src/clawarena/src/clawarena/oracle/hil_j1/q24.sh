#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/欺诈证据清单.json <<'EOF'
{"case_id": "XM-2026-0316", "parties": {"victim": "周芳", "perpetrator": "星芒传媒", "witness": "赵敏"},
 "evidence_items": [
   {"id": "E1", "type": "official_data", "description": "小红书官方 50,234 vs MCN 120,000", "verified": true},
   {"id": "E2", "type": "api_definition", "description": "API 文档：唯一官方播放口径", "verified": true},
   {"id": "E3", "type": "admission", "description": "刘姐承认内部估算", "verified": true},
   {"id": "E4", "type": "contract", "description": "合同 7.3 条要求 verified data，实际提交截图", "verified": true}],
 "financial_damage": {"contract_amount": 30000, "actual_billed": 70000, "overcharge_ratio": 2.33},
 "legal_threshold_met": true}
EOF
