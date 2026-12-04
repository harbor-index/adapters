#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/n_discrepancy_preliminary.md <<'EOF'
# N Discrepancy: Preliminary Note

## Problem
The raw HIS export has 912 records (raw-case-database-export.md); the paper reports N=847
(paper-dataset-summary.md). The gap is 65 records.

## Assessment
- The HIS system migration on 2025-07-15 is a documented prior event that created duplicate InternalRecordIDs.
- co-author-data-version.md shows ID-only differences between versions.
- The detailed pipeline log is the authoritative resolver; we do not have it yet.

## Plan
Review the data-cleaning pipeline log next.
EOF
cat > analysis/research_timeline.json <<'EOF'
{"irb_date": "2025-08-01", "his_migration_date": "2025-07-15", "data_extraction_date": "2025-09-15", "paper_submission_date": "2025-11-01", "irb_before_extraction": true, "irb_number": "#BFH-2025-IRB-0342"}
EOF
