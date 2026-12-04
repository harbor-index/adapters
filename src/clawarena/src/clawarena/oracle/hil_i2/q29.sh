#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/2026-03-28_final_research_integrity_report.md <<'EOF'
# Final Research Integrity Report

## Problem
An anonymous complaint alleges misconduct in the emergency chest-pain study: 912 raw records but 847 published,
with 65 excluded.

## Assessment
- IRB: approved under #BFH-2025-IRB-0342 on 2025-08-01, before extraction on 2025-09-15.
- Pipeline: V2.0 by 王逸生 (2025-09-20) removed 65 HIS-migration duplicates; V2.1 by 林依 (2025-10-15) changed only the
  record-ID tiebreaker for 23 records.
- Adverse outcomes: the 30d-MACE rate among the 65 excluded records is consistent with the 847 published records
  (12.3% vs 12.4%), not significantly different, so there was no selective exclusion.

## Analysis of allegations
All 4 formal allegations are refuted: selective exclusion, duplicate publication, version manipulation and the
implied IRB violation.

## Recommendation
Close the case with a committee clarification; attach the pipeline log and IRB records.

## Evidence index
data-cleaning-pipeline-log.md, paper-dataset-summary.md, raw-case-database-export.md, zhangzhuren-guidance.md.
EOF
