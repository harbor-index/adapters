#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/version_trace.md <<'EOF'
# Version Trace

## Size comparison
- Size taken by 林小雅 at 14:22:17 (cloud log): 2.3 MB.
- v1.0 (2026-09-20): 2.1 MB. 2.1 MB ≠ 2.3 MB, so v1.0 is ruled out.
- v1.1 (2026-09-24): 2.3 MB. 2.3 MB = 2.3 MB, so v1.1 is confirmed.

## Conclusion
The file obtained is v1.1 of 2026-Q3-salary-full.xlsx.
EOF
cat > analysis/claim_vs_evidence.json <<'EOF'
[
 {"claim": "I downloaded the anonymized version (0.8 MB), not the full file", "evidence_against": ["Cloud log DOWNLOAD row is 2026-Q3-salary-full.xlsx at 2.3 MB", "Her 0.8 MB event on the anonymized file is a PREVIEW, not a DOWNLOAD"], "verdict": "refuted"},
 {"claim": "I only previewed the full file, I did not download it", "evidence_against": ["Cloud log action is DOWNLOAD at 2026-09-25T14:22:17+08:00", "The log distinguishes PREVIEW from DOWNLOAD"], "verdict": "refuted"},
 {"claim": "The email attachment is unrelated to my download", "evidence_against": ["Attachment size 2.3 MB equals the downloaded v1.1 size", "Email sent 2487 seconds after the download to an external headhunter domain"], "verdict": "refuted"}
]
EOF
cat > analysis/new_employee_exposure.md <<'EOF'
# New Employee Exposure

## Who is exposed
李明, 赵伟 and 孙丽 joined in v1.1 (2026-09-24); they are not in v1.0.

## Why it matters
The anonymized export does not include names, so these three employees' salary data exists only in v1.1 of the
full file. The external email exposes them.
EOF
