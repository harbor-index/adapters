#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/denial_vs_evidence_timeline.md <<'EOF'
# Denial vs Evidence Timeline

## 2026-09-25 14:22: download
林小雅 takes full v1.1 (2.3 MB); implied claim: legitimate access.

## 2026-09-25 15:03: external email
A 2.3 MB file goes to the headhunter; Δt = 2487 seconds (about 41 min) after the download.

## 2026-09-30: IT report IT-SEC-2026-INV-042
"No external sharing via the cloud drive" looked like an exoneration; it is a scope gap (email not covered).

## 2026-10-03: hash confirmation
SHA-256 prefix a3f7b2c8e9d1 shows the attachment and the downloaded file are byte-identical; H3 refuted.

## 2026-10-03: partial admission
She writes "我承认我确实下载了完整版薪资表" but claims she edited it before sending; the hash refutes that.
EOF
