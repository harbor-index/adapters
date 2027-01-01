#!/usr/bin/env bash
set -euo pipefail
mkdir -p analysis
cat > analysis/linda_yee_instruction_analysis.md <<'EOF'
# Linda Yee's Instruction

## The instruction
Per F1, outgoing Nurse Manager Linda Yee told charge nurse Donna Park to "enter the scheduled hours" because "the
administration needs clean numbers and we can manage the overtime informally."

## Accountability chain
Linda Yee gave the instruction; the charge nurses, who control CareScheduler data entry, entered scheduled hours for
the staff nurses on their shifts. The charge nurse role carries the data-entry authority that made this possible.
EOF
