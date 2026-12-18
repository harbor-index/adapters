#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/stakeholder_action_timeline.md <<'EOF'
# Stakeholder Action Timeline

- 2024-11-26 09:47 EST: Alex Rivera received the researcher's disclosure.
- 2024-11-26 11:30 EST: Sana Mehta (CTO) and Jordan Park (CEO) notified.
- 2024-11-26 11:52 EST: Diego Santos disabled the vulnerable endpoint (same-day containment).
- 2024-11-26 12:15 EST: Alex engaged Jake Morrison for scope analysis.
- W1: Diego commissioned and delivered the access-log analysis (2,340 records confirmed).
- W1-W2: API keys for affected pipelines rotated; Jordan's disclosure-strategy decisions moved from a phased to a full notification.
- 2024-12-07: final customer notification sent and reviewed by outside counsel.
EOF
