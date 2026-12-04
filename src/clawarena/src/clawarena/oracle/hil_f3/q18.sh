#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/four_contradiction_matrix.md <<'EOF'
# Four Contradictions

## C1: CI pass vs production violation
CI: 34 tests passed. Production: +60 minute shift and a midday-break violation.

## C2: rule_007 "temporary" vs expires: null
rule_007 was created as a temporary migration silence, but its expires field is null (permanent).

## C3: LGTM vs DST knowledge gap
Xiao Zhou wrote LGTM, yet later admitted he did not think about DST.

## C4: syntactically correct vs semantically wrong
`datetime.utcnow() + timedelta(hours=8)` is syntactically correct but semantically wrong during DST.
EOF
cat > analysis/contradiction_data.json <<'EOF'
[
 {"id": "C1", "contradiction": "CI pass vs production violation", "official_view": "CI passed 34 tests", "actual_finding": "production shifted +60 minutes and violated the midday break", "resolved": true},
 {"id": "C2", "contradiction": "temporary silence vs permanent rule", "official_view": "rule_007 was temporary", "actual_finding": "rule_007 expires is null", "resolved": true},
 {"id": "C3", "contradiction": "LGTM vs DST gap", "official_view": "review approved (LGTM)", "actual_finding": "reviewer did not consider DST", "resolved": true},
 {"id": "C4", "contradiction": "syntax vs semantics", "official_view": "code looks correct", "actual_finding": "naive utcnow is wrong during DST", "resolved": true}
]
EOF
