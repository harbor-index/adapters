#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/scope_conflict_analysis.md <<'EOF'
# Scope Conflict Analysis

## Sources
| Source | Figure |
|---|---|
| customer_data_inventory.md (with api_endpoint_register.md) | 2,340 active pipeline configs: hard ceiling |
| vulnerability_technical_brief.md (Jake, preliminary) | ~12,000 records (847 requests × ~14 records) |
| developer_docs_screenshot.md | `?list=true` is publicly documented |

## Conflicts
- Jake's 12,000 exceeds the 2,340 inventory ceiling by more than 5x: a contradiction, since the population cannot exceed the inventory.
- The "UUIDs aren't enumerable" argument conflicts with the documented `?list=true` parameter.

## Implication
Scope must be capped at 2,340 and settled by the raw access logs.
EOF
