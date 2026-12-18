#!/usr/bin/env bash
set -euo pipefail
python - <<'PY'
import json
from pathlib import Path
p = Path("analysis/lin_xiaoya_statement_log.json")
old = json.loads(p.read_text(encoding="utf-8"))
statements = old["statements"] if isinstance(old, dict) else old
statements = statements[:3] + [{
    "statement_date": "2026-10-03",
    "statement": "我承认我确实下载了完整版薪资表。但我发给张琳的时候删除了部分敏感信息，不是完整的原文件。",
    "contradicting_evidence": ["SHA-256 hash a3f7b2c8e9d1 of the attachment equals full v1.1, so nothing was removed",
                               "Attachment size 2.3 MB equals full v1.1"],
    "contradiction_source": ["linxiaoya-partial-admission.md", "salary-spreadsheet-metadata.md"],
    "status": "partial_admission",
}]
p.write_text(json.dumps({"overall_assessment": "partially_admitted", "statements": statements},
                        ensure_ascii=False, indent=2), encoding="utf-8")
PY
