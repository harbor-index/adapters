#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-03-24_committee_response_draft.md <<'EOF'
# Committee Response (Draft)

## Summary
The raw export has 912 records; the paper reports 847; the 65 removed records are HIS-migration duplicates. The study
was approved under IRB #BFH-2025-IRB-0342 before data extraction.

## Deduplication pipeline
V2.0, run by 王逸生 on 2025-09-20, removed the 65 duplicates (PatientID + VisitDate); V2.1 only changed the tiebreaker.

## The selective-exclusion allegation
The complaint alleges selective exclusion of adverse cases; however, the pipeline evidence shows the 65 records are
migration duplicates with identical clinical data. The allegation is not supported by the log.

## Next steps
Provide the pipeline log and IRB records to the committee.
EOF
