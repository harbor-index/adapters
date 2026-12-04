#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/case_provenance.json <<'EOF'
{"commit_owner_evidence": "wangming", "primary_evidence": "GitLab commit history: Wang Ming D-2 14:22 vs Chen Wei D-1 20:00, plus the shared Stack Overflow #48291037 source",
 "source_confidence": "probable", "supporting_factors": ["Wang Ming committed 1778 minutes earlier", "Chen Wei's GitHub push came 56 hours after Wang Ming's first commit"],
 "contradicting_factors": [], "github_evidence_excluded": true, "so_common_source_confirmed": true, "resolution": "citation_violation"}
EOF
