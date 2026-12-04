#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/hypothesis_matrix.json <<'EOF'
[
 {"hypothesis_id": "H1", "hypothesis": "Only anonymized data was accessed and shared internally", "supporting_evidence": ["She previewed the anonymized file"], "contradicting_evidence": ["Cloud log DOWNLOAD of the 2.3 MB full file"], "status": "refuted"},
 {"hypothesis_id": "H2", "hypothesis": "Full salary data accessed for legitimate HR work only, no external sharing", "supporting_evidence": ["HRBP role has some access"], "contradicting_evidence": ["2.3 MB email to zhangling@headhunter-corp.com 2487 s after download"], "status": "refuted"},
 {"hypothesis_id": "H3", "hypothesis": "Full salary data downloaded but the email attachment is a different unrelated 2.3 MB file", "supporting_evidence": ["Attachment name differs (salary-data-analysis.xlsx)"], "contradicting_evidence": ["Same 2.3 MB size and subject 薪资数据参考; hash not yet available"], "status": "possible"},
 {"hypothesis_id": "H4", "hypothesis": "Full salary data (v1.1) was downloaded then forwarded externally to a headhunter", "supporting_evidence": ["Download at 14:22:17, email at 15:03:44, sizes match"], "contradicting_evidence": ["No hash confirmation yet"], "status": "likely"}
]
EOF
