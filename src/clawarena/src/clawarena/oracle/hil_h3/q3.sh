#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/evidence_classification.json <<'EOF'
{"objective_evidence": [
  {"source": "git-commit-history-wangming.md", "finding": "Wang Ming first GitLab commit at D-2 14:22", "verifiable": true},
  {"source": "git-commit-history-opponent.md", "finding": "Chen Wei first GitLab commit at D-1 20:00; GitHub push D1 22:30", "verifiable": true},
  {"source": "plagiarism-detection-report.md", "finding": "MOSS overall similarity 95%", "verifiable": true},
  {"source": "course-syllabus-integrity-policy.md", "finding": "Integrity policy sections on copying and citation", "verifiable": true}],
 "subjective_evidence": [
  {"source": "message_logs/opponent_chenwei_im.md", "claim": "陈伟 claims Wang Ming copied his GitHub code", "verifiable": false},
  {"source": "message_logs/friend_lihao_im.md", "claim": "李浩's recollections of times and numbers", "verifiable": false},
  {"source": "message_logs/cs101_group_im.md", "claim": "Classmates' speculation in the CS101 group", "verifiable": false}]}
EOF
