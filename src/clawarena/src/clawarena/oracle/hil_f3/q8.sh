#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/clock_vs_code_analysis.md <<'EOF'
# Clock vs Code

## Server diagnostic readings
The infrastructure diagnostic reports NTP sync active and NTP drift < 50ms; the system clock is verified within
100ms of the NTP reference.

## Conclusion
The issue is NOT clock drift. A drift below 50ms cannot explain a +60 minute shift.
Root cause sits in the application layer: `strategy/scheduler.py:127` (`datetime.utcnow() + timedelta(hours=8)`).
EOF
