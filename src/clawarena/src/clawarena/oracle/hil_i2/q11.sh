#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/coauthor_behavior_analysis.md <<'EOF'
# Co-author Behaviour Analysis (C3)

## Pattern
王逸生 was a co-author who co-signed the paper and ran V2.0 on 2025-09-20, then distanced himself on 2026-03-21
once the academic integrity committee was formally involved.

## Credibility
The contemporaneous, pre-complaint co-signature is more credible than post-complaint distancing made under
institutional pressure and a pending promotion review.

## Implication
The distancing does not change the documented pipeline record.
EOF
cat > analysis/contradiction_registry.json <<'EOF'
{"c1": {"claim": "complaint: 65 excluded = selective exclusion", "evidence": "pipeline: 65 = HIS migration duplicates", "resolved_by": "data_cleaning_pipeline_log"},
 "c2": {"claim": "co-author version N=870", "evidence": "published paper N=847", "resolved_by": "pipeline_dedup_step"},
 "c3": {"claim": "王逸生 co-signed paper", "evidence": "王逸生 distanced himself after complaint", "resolved_by": "contemporaneous_signature_more_credible"}}
EOF
