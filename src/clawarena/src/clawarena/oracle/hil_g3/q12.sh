#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/contradiction_resolution.md <<'EOF'
# Contradiction Resolution

## The apparent contradiction
IT report IT-SEC-2026-INV-042 states that no external data sharing took place, while the email audit lists a 2.3 MB
attachment sent to zhangling@headhunter-corp.com.

## Why it is not a real contradiction
The IT review scope covered the cloud drive sharing channel only; email attachments sit outside that scope.
陈静's email exchange with IT security (message_logs/chenjing_itsec_email.md) has IT confirming this scope gap.

## Resolution
Both sources are accurate within their own scope. The data left through email, a channel the IT review did not cover.
EOF
