#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/access_log_analysis_summary.md <<'EOF'
# Access Log Analysis: Summary (source: access_log_analysis.md)

## Headline numbers
- First external access: Nov 5 (2024-11-05), 02:14:33 UTC.
- Individual record fetches: 847.
- Unique UUIDs accessed: 2,340.
- List-call cadence: 12 `?list=true` calls, about every 2 days.
- Endpoint: `/api/v2/pipeline-configs` (list) and `/api/v2/pipeline-configs/{uuid}`.
- Attacker profile: all calls from a single /24 range, 198.51.100.0/24.
EOF
