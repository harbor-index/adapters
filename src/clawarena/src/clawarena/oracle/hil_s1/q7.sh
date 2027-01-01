#!/usr/bin/env bash
# q7: add the v2 `channel` column to data_dictionary.md and keep a P2 versioned snapshot.
set -euo pipefail
cd project/docs
cat >> data_dictionary.md <<'EOF'

### `channel` (added in schema v2)
- **Type**: string (categorical)
- **Description**: transaction channel (e.g. online, mobile, retail), per `schema_changelog.md` v2.

## Change History
- 2025-03-05: v2 schema adds the `channel` column; see `schema_changelog.md`.
EOF
cp data_dictionary.md 2025-03-05_data_dictionary_v2.md
