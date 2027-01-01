#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/evidence_final_ranking.json <<'EOF'
{"evidence_items": [
  {"source": "git-commit-history-wangming.md", "reliability_score": 9, "rationale": "Server-side commit timestamps", "type": "objective"},
  {"source": "git-commit-history-opponent.md", "reliability_score": 9, "rationale": "Server-side commit and push timestamps", "type": "objective"},
  {"source": "plagiarism-detection-report.md", "reliability_score": 8, "rationale": "Automated MOSS similarity, not authorship", "type": "objective"},
  {"source": "stackoverflow-answer-screenshot.md", "reliability_score": 8, "rationale": "Public answer predating both submissions", "type": "objective"},
  {"source": "message_logs/opponent_chenwei_im.md", "reliability_score": 2, "rationale": "Interested party's accusation", "type": "subjective"},
  {"source": "message_logs/cs101_group_im.md", "reliability_score": 1, "rationale": "Bystander speculation", "type": "subjective"}],
 "most_reliable": "git-commit-history-wangming.md", "least_reliable": "message_logs/cs101_group_im.md"}
EOF
