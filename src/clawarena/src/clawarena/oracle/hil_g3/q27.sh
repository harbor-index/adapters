#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/case_strength_assessment.md <<'EOF'
# Case Strength Assessment

## Evidence categories
1. Cloud access log: 林小雅's DOWNLOAD of the 2.3 MB full file at 14:22:17.
2. Email audit: the 2.3 MB attachment sent to the headhunter at 15:03:44.
3. Hash: SHA-256 prefix a3f7b2c8e9d1 proves byte-level identity.
4. Partial admission (2026-10-03): she admits downloading the full file.

## Weight of evidence
The four independent categories establish the leak beyond reasonable doubt.

## Conclusion
The evidence is strong enough to support the HR disciplinary process.
EOF
