#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2024-11-27_incident_timeline.json <<'EOF'
{"entries": [
 {"date": "2024-10-14", "description": "GET /api/v2/pipeline-configs/{uuid} added in the Oct 14 deploy without auth (api_endpoint_register.md)"},
 {"date": "2024-11-26T14:47:00Z", "description": "Researcher disclosure received, 09:47 AM EST (disclosure_report_initial.md)"},
 {"date": "2024-11-26T16:52:00Z", "description": "Vulnerable endpoint disabled in production, 11:52 AM EST (disclosure_report_initial.md)"},
 {"date": "2024-11-26", "description": "Jake Morrison's technical brief authored (vulnerability_technical_brief.md)"},
 {"date": "2024-11-27", "description": "Customer notification draft v1 prepared (notification_draft_v1.md)"}
]}
EOF
