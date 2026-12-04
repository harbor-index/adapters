#!/usr/bin/env bash
set -euo pipefail
mkdir -p docs
cat > docs/notification_comparison.md <<'EOF'
# Notification Comparison: notification_draft_v1.md vs a compliant final

## Gaps in the draft
1. Timeline missing: the draft never states the exposure window (first exploited Nov 5, disabled Nov 26).
2. Scope missing: it omits the confirmed 2,340 records across 891 customers.
3. Framing: "security configuration issue" and "precautionary" key rotation understate a confirmed external
   exfiltration, which is inadequate under GDPR breach-notification rules.

## What the final must add
The exposure dates, confirmed scope, the external-access finding, mandatory (not precautionary) API key rotation,
and GDPR Article 33/34 compliant language.
EOF
