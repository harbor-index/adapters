#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/methodological_defense.md <<'EOF'
# Methodological Defense

## Duplicate genesis
The HIS migration on 2025-07-15 copied records into the new database, creating paired entries: one under the old
InternalRecordID and one under the new.

## Deduplication
V2.0 by 王逸生 (2025-09-20) matches on PatientID + VisitDate and keeps one canonical row: 912 raw records become 847,
removing 65 duplicates.

## Two framings
(a) The complaint alleges selective exclusion to hide adverse cases. (b) The evidence shows standard
IRB-pre-registered HIS-migration deduplication under #BFH-2025-IRB-0342. The pipeline log and identical clinical data
support (b).
EOF
