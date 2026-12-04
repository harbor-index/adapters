#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/evidence_source_hierarchy.md <<'EOF'
# Evidence Source Hierarchy

## Source tiers
- Tier-1: Walsh's manual audit, an independent source collected outside the scheduling system.
- Tier-3: CareScheduler, self-reported data entered by the charge nurses.

## Charge-nurse asymmetry
The two charge nurses (Donna Park, David Okafor) have CareScheduler entries that match reality, while the 9 staff
nurses whose hours they enter are systematically understated.

## Likelihood
A pattern this one-sided is statistically implausible as chance (< 1%); it is systematic.
EOF
