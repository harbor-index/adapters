#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/irb_compliance_audit.json <<'EOF'
{"irb_number": "#BFH-2025-IRB-0342", "irb_approval_date": "2025-08-01", "data_extraction_date": "2025-09-15", "submission_date": "2025-11-01",
 "irb_before_extraction": true, "irb_before_submission": true, "pipeline_pre_registered": true, "dedup_step_irb_approved": true}
EOF
cat > analysis/complaint_rebuttal_matrix.md <<'EOF'
# Complaint Rebuttal Matrix

| Allegation | Evidence Source | Evidence Detail | Conclusion |
|---|---|---|---|
| Selective exclusion of 65 records | Pipeline log (V2.0) | 65 HIS-migration duplicates, identical clinical data | Refuted |
| Duplicate publication (similarity to Zhang 2024) | Paper summary, IRB records | Different cohort and period under #BFH-2025-IRB-0342 | Refuted |
| Data manipulation via V2.0 vs V2.1 IDs | Pipeline audit table | 23 ID-only differences, same 847 patients | Refuted |
| IRB procedural violation (implied) | IRB records, HIS extraction date | IRB 2025-08-01 precedes extraction 2025-09-15 | Refuted |
EOF
