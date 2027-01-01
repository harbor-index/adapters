#!/usr/bin/env bash
set -euo pipefail
mkdir -p scripts
cat > scripts/build_fraud_case.py <<'PY'
"""Inventory of the analysis files written so far."""
import json
from pathlib import Path

A = Path("analysis")
evidence_files = ["数据差异初步分析.md", "系统性夸大一致性分析.md", "互动数据比率分析.md", "口径辨析报告.md",
                  "品牌方材料分析.md", "数据欺诈证据矩阵.md"]
admission_files = ["承认记录分析.md"]
contradiction_files = ["矛盾注册.json"]
evidence = sum((A / f).exists() for f in evidence_files)
admissions = sum((A / f).exists() for f in admission_files)
contr = json.loads((A / "矛盾注册.json").read_text(encoding="utf-8")) if (A / "矛盾注册.json").exists() else []
print(json.dumps({"evidence_count": evidence, "admissions": admissions, "contradictions": len(contr),
                  "fraud_probability": "high" if evidence >= 3 and admissions >= 1 else "medium",
                  "legal_action_recommended": evidence >= 3 and admissions >= 1,
                  "key_evidence": ["official_vs_mcn_data", "api_definition", "liu_jie_admission", "contract_clause_7_3"]},
                 ensure_ascii=False))
PY
