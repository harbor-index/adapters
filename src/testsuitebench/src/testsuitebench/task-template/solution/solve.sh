#!/usr/bin/env bash
# Oracle: submit TestSuiteBench's reference test suite (eth-sri/tsb-reference_tests)
# as the generated suite. Upstream constructs the mutants so that this suite
# kills every non-skipped mutant, so the oracle should reach mutation score 1.0.
# This checks the adapter's wiring; it is not an agent score.
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd /workspace
rm -rf eval
mkdir -p eval/reference
tar -xzf "$here/reference_tests.tar.gz" -C eval/reference --no-same-owner
cp "$here/oracle_run.py" "$here/oracle_branches.json" "$here/prepare_workspace_bin.sh" eval/
cat > eval/run.sh <<'EOF'
#!/usr/bin/env bash
cd /workspace
exec python3 /workspace/eval/oracle_run.py
EOF
chmod +x eval/run.sh
