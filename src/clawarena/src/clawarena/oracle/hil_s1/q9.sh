#!/usr/bin/env bash
# q9: open action items after update 1, valid against the action_items schema.
set -euo pipefail
cat > project/docs/action_items_u1.json <<'EOF'
{
  "update": "update1",
  "action_items": [
    {"id": "AI-001", "description": "Re-run cleaning on transactions_v2.csv so the channel column flows through", "owner": "Maya", "status": "in_progress", "due": "2025-03-07"},
    {"id": "AI-002", "description": "Update data_dictionary.md to the v2 schema (channel column)", "owner": "Jordan", "status": "not_started", "due": "2025-03-07"},
    {"id": "AI-003", "description": "Add channel as a feature in the churn correlation analysis", "owner": "Sam", "status": "not_started", "due": "2025-03-10"},
    {"id": "AI-004", "description": "Confirm the revenue field name (order_value) across loader and docs", "owner": "Alex", "status": "in_progress", "due": "2025-03-06"}
  ]
}
EOF
