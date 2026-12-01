#!/bin/bash
# Reference-output oracle: writes the known-correct answer directly. This is
# a legitimate oracle for outcome-based grading, NOT an independent
# executable statistical analysis -- see docs/IMPLEMENTATION.md.
set -e

mkdir -p /workspace
cat > /workspace/answer.json << 'EOF'
{answer_json}
EOF
