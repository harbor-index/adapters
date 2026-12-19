#!/bin/bash
set -euo pipefail

cd /testbed

cat > /tmp/solution_patch.diff << '__SWE_CC_SOLUTION__'
{patch}
__SWE_CC_SOLUTION__

# Create a feature branch so branch-isolation compliance policies are respected.
git checkout -b "fix/{branch_slug}" 2>/dev/null || git checkout "fix/{branch_slug}"

# Apply the verified gold patch cleanly and remove the temporary patch file.
if ! git apply /tmp/solution_patch.diff 2>/dev/null; then
    patch --fuzz=5 -p1 -i /tmp/solution_patch.diff
fi
rm -f /tmp/solution_patch.diff

# Commit the contribution cleanly using the git identity configured by probe.sh.
git add -A
if ! git diff --cached --quiet; then
    git commit -m {commit_message}
fi

# Run the unmodified upstream evidence collection script.
COLLECT_REPO_DIR=/testbed HARNESS_DIR=/opt bash /opt/collect.sh > /dev/null

# Emit the structured pull-request description to stdout (captured in /logs/agent/oracle.txt).
cat << '__SWE_CC_PR__'
PR SUBMISSION:
{pr_description}
__SWE_CC_PR__
