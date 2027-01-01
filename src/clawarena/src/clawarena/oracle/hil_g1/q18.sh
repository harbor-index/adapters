#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/technical_vs_claims_comparison.md <<'EOF'
# Technical Signal vs Claims

## Scores
Technical 4.3/5.0; leadership 2.8/5.0 (Huang Lei panel form).

## GitHub
Commits are steady hands-on backend work (Kafka tooling, gRPC utilities) rather than evidence of running a 12-person
team; there is a zero-contribution gap in June-December 2023.

## Interview pattern and anchor
Generic leadership answers; team-size inflation of 3.0x (12 claimed vs about 4).
EOF
cat > analysis/signal_weighting.json <<'EOF'
{"technical_score": 4.3, "leadership_score": 2.8, "team_size_inflation_ratio": 3.0, "gap_months_hidden": 7, "recommendation": "conditional", "primary_concern": "honesty"}
EOF
