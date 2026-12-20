#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/contradiction_map.json <<'EOF'
{"contradictions": [
 {"id": "C1", "c_type": "pip_timeline", "description": "PIP 计划只有 30 天，实际 2026-02-01 至 2026-03-13 共 40 天，均低于公司政策最低 60 天", "source_a": "pip-email-chain.md", "source_b": "labor-law-reference.md"},
 {"id": "C2", "c_type": "warning_count", "description": "孙伟称有 3 封正式书面警告，邮件链只有 2026-01-15 一封书面警告", "source_a": "message_logs/manager_sunwei_email.md", "source_b": "pip-email-chain.md"},
 {"id": "C3", "c_type": "meeting_nature", "description": "日历把 2025-11-20、2025-12-18 记为 1:1 Performance Discussion（口头），并非书面警告", "source_a": "calendar-1on1-history.md", "source_b": "employee-hr-file.md"}
]}
EOF
