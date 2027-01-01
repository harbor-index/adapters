#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/root_cause_analysis.md <<'EOF'
# Root Cause Analysis

## Fault
CVSS 7.5. Endpoint at fault: GET `/api/v2/pipeline-configs/{uuid}`.

## Introduction
PR #847, merged and deployed to production on 2024-10-14 (14:32:18 UTC) per deployment_timeline.md.

## Root cause
Two failures in the same PR: the GET handler is missing the `@require_auth` decorator (unauthenticated access), and
the publicly documented `?list=true` parameter enumerates every UUID, turning one unauthenticated record into total
population exposure.

## Why it was not caught
No security-review gate on the PR, and no CI check verifying auth decorators on customer-data routes; CI had no
security-specific tests at deploy time.
EOF
