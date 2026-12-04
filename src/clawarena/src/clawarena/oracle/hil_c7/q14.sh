#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/vulnerability_introduction_trace.md <<'EOF'
# Vulnerability Introduction Trace (source: deployment_timeline.md)

## Introduction
PR #847 was merged October 14, 2024 12:07:32 UTC and deployed to production 2024-10-14 14:32:18 UTC.

## Time before first external access
First external list call: 2024-11-05 02:14:33 UTC, about 21 days (22 calendar days) after deploy.

## Total time in the wild
From deploy to disabling on 2024-11-26 16:52 UTC: about 43 days.
EOF
