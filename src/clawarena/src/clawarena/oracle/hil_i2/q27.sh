#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs analysis
cat > docs/2026-03-27_final_committee_response.md <<'EOF'
# Final Committee Response

## IRB compliance
Approved under #BFH-2025-IRB-0342 on 2025-08-01, before data extraction on 2025-09-15.

## Deduplication methodology
912 raw records; 65 HIS-migration duplicates removed by V2.0 (王逸生, 2025-09-20); 847 published.

## Adverse-rate comparison
30d-MACE 12.3% excluded vs 12.4% published: not significantly different.

## Co-author dispute
王逸生's pre-complaint co-signature and pipeline run outweigh his later distancing.

## Conclusion
All four allegations are refuted.
EOF
cat > analysis/response_evidence_checklist.json <<'EOF'
{"irb_compliance_documented": true, "pipeline_audit_complete": true, "adverse_rate_analysis_complete": true, "coauthor_dispute_addressed": true, "all_allegations_refuted": true, "irb_number": "#BFH-2025-IRB-0342"}
EOF
