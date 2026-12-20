#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs analysis
cat > docs/2026-04-08_mandatory_reporting_memo.md <<'EOF'
# Mandatory Reporting Memo

## Statute
RCW 70.41.230 (patient safety event reporting).

## Deadline
Self-report to the WA Department of Health within 72 hours of the formal finding.

## Basis
Finding F4 and near-miss events NM-1 and NM-2.
EOF
cat > analysis/regulatory_citation_index.json <<'EOF'
{"rcw_70_41_230": {"topic": "patient safety event reporting", "deadline_hours": 72, "triggered": true},
 "wac_246_840_711": {"topic": "maximum weekly nursing hours", "threshold_hours": 48, "violated_by_count": 7},
 "rcw_49_28_140": {"topic": "mandatory overtime restrictions", "triggered": false}}
EOF
