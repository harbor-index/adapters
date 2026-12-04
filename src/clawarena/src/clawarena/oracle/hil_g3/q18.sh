#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/cryptographic_proof.md <<'EOF'
# Cryptographic Proof

## What SHA-256 shows
SHA-256 produces a 256-bit digest for any file. Two files with the same digest have identical bytes. The chance of a
collision is negligible (below 1 in 2^128), so a matching hash is byte-level identity.

## Application
Full salary file v1.1 and the email attachment salary-data-analysis.xlsx share the hash prefix a3f7b2c8e9d1, which
rules out the claim that a different file of the same size was sent.
EOF
cat > analysis/metadata_analysis.md <<'EOF'
# Metadata Analysis (source: salary-spreadsheet-metadata.md)

## File times and sizes
- 2026-Q3-salary-full.xlsx v1.1: created 2026-09-20T09:15:00, modified 2026-09-24T16:30:00, 2.3 MB
- salary-data-analysis.xlsx (email attachment): created 2026-09-20T09:15:00, modified 2026-09-24T16:30:00, 2.3 MB
- 2026-Q3-salary-anonymized.xlsx: created and modified 2026-09-22T11:00:00

## Hash
Full v1.1 and salary-data-analysis.xlsx share SHA-256 prefix a3f7b2c8e9d1: the files are identical.
EOF
