#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/co_author_discrepancy.md <<'EOF'
# Co-author Dataset Discrepancy

## Totals match
Both V2.0 (Wang Yisheng) and V2.1 (Lin Yi) produce the same count: 847 unique encounters from 912 raw records.

## The real delta
23 records differ only in InternalRecordID selection (V2.0 keeps REC-NEW-*, V2.1 keeps REC-OLD-*). Age, gender,
triage level and 30d-MACE are identical in all 23.

## Resolution
V2.1 is the authoritative published version because the oldest ID is the pre-migration original record. This is a
record-selection artefact, not data manipulation.
EOF
