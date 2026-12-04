#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/pipeline_authorship_analysis.md <<'EOF'
# Pipeline Authorship Analysis

## V2.0: core deduplication
V2.0 was run by 王逸生 on 2025-09-20; it contains the core HIS-deduplication logic (PatientID + VisitDate) that
removed the 65 migration duplicates.

## V2.1: minor change
V2.1, run by 林依 on 2025-10-15, is a minor field rename / tiebreaker preference change (oldest instead of newest
InternalRecordID); it adds no case-removal logic.

## Complaint narrative vs evidence
The complaint says 林依 manipulated the data alone; the pipeline log shows 王逸生 authored the critical deduplication
step. The log supports the evidence, not the complaint.
EOF
