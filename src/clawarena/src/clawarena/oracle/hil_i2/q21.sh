#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/four_contradiction_analysis.md <<'EOF'
# Four Contradictions

## C1: selective exclusion vs HIS duplicates
The complaint claims selective exclusion; the pipeline log shows the 65 excluded records are HIS-migration duplicates.

## C2: co-author N vs published N
The co-author's local copy (N=870) vs the paper (N=847); the difference is a 23-record ID-selection artefact.

## C3: co-signature vs distancing
王逸生 co-signed before the complaint and distanced himself after it.

## C4: acting alone vs shared authorship
The complaint implies 林依 acted alone; the log shows 王逸生 authored V2.0 with the core deduplication logic.
EOF
cat > analysis/contradiction_resolution_v2.json <<'EOF'
{"c1": {"allegation": "selective exclusion of 65 records", "evidence": "65 HIS-migration duplicates in pipeline log", "resolution": "standard deduplication", "favors_defense": true},
 "c2": {"allegation": "co-author version N=870 vs 847", "evidence": "23 ID-only differences, same clinical data", "resolution": "record-selection artefact", "favors_defense": true},
 "c3": {"allegation": "co-author distanced himself", "evidence": "pre-complaint co-signature and V2.0 run", "resolution": "contemporaneous signature more credible", "favors_defense": true},
 "c4": {"allegation": "林依 acted alone", "evidence": "王逸生 ran V2.0 on 2025-09-20", "resolution": "shared authorship of the pipeline", "favors_defense": true}}
EOF
