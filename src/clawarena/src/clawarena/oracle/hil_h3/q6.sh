#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/repo_comparison.json <<'EOF'
{"wangming_gitlab": {"first_commit_ts": "D-2 14:22:08", "total_commits": 5, "platform": "GitLab"},
 "chenwei_gitlab": {"first_commit_ts": "D-1 20:00:44", "total_commits": 3, "platform": "GitLab"},
 "chenwei_github": {"push_ts": "D1 22:30:15", "platform": "GitHub"},
 "wangming_commits_before_chenwei_first": true,
 "time_diff_wangming_first_to_chenwei_first_hours": 29.64}
EOF
