#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/reporting_culture_analysis.md <<'EOF'
# Reporting Culture Analysis

## Counts (incident_log_icucardiac.md)
ClinAlert submissions fell from 9 in Q4 2025 to 3 in Q1 2026, a 67% decline.

## Mechanism
Exhausted nurses on excessive hours fear blame and skip formal reports, so administration reads "no reports = no
problem" while the floor knows otherwise.

## Implication
The decline signals under-reporting, not improved safety.
EOF
cat > analysis/near_miss_risk_model.md <<'EOF'
# Near-Miss Risk Model

## Cognitive load evidence
Trinkoff et al. 2011: sustained long hours produce impairment equivalent to 0.08% BAC.
JONA 2010: shifts beyond 12.5 hours raise medication-error risk.

## Model
Error probability rises with consecutive hours on duty; nurses at 68-72 h/week sit at the top of the curve.

## Observed near-miss events
NM-1 (~19 h on shift, dosage confusion) and NM-2 (~hour 14, wrong route) fit this model; neither was filed.
EOF
