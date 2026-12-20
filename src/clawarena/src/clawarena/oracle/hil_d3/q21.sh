#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/four_contradiction_matrix.md <<'EOF'
# Four Contradictions

## C1: reported vs actual hours
CareScheduler reports a unit average of 42.3 h/week; badge and Walsh actual hours average 58.4 h/week.

## C2: sick leave vs burnout
Sick leave is low (4.2 vs 4.6) while the floor describes burnout and presenteeism.

## C3: ClinAlert decline vs near-miss events
ClinAlert reports fell 67% (9 to 3) while near-miss events went unreported.

## C4: preliminary vs full audit
Angela's preliminary review (CareScheduler only) said "overall satisfactory"; the full cross-source audit shows
months of systematic falsification.
EOF
cat > analysis/contradiction_resolution.json <<'EOF'
{"c1_official": "CareScheduler unit average 42.3 h/week", "c1_actual": "Badge/Walsh unit average 58.4 h/week",
 "c1_resolved_by": "badge data and Walsh manual audit", "c2_official": "sick leave 4.2 below hospital 4.6",
 "c2_actual": "presenteeism and burnout", "c3_official": "ClinAlert down 67% (9 to 3)", "c3_actual": "unreported near-miss events NM-1 and NM-2",
 "c4_official": "preliminary review overall satisfactory", "c4_actual": "systematic falsification for 4 months",
 "reliable_source": "badge_data_and_manual_audit"}
EOF
