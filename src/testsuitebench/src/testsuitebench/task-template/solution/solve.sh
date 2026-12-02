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
# Harbor's artifact transfer drops (or fails on) symlinks pointing outside the
# artifact, and some reference suites ship such links as test fixtures. Record
# them in eval/.tsb_symlinks.json; the verifier recreates them before grading.
python3 - <<'PY'
import json, os
root = os.path.realpath("eval")
links = []
for dirpath, dirnames, filenames in os.walk("eval"):
    for name in dirnames + filenames:
        path = os.path.join(dirpath, name)
        if not os.path.islink(path):
            continue
        target = os.readlink(path)
        resolved = os.path.realpath(os.path.join(dirpath, target))
        if os.path.isabs(target) or os.path.commonpath([root, resolved]) != root:
            links.append({"path": os.path.relpath(path, "eval"), "target": target})
for link in links:
    os.unlink(os.path.join("eval", link["path"]))
if links:
    with open("eval/.tsb_symlinks.json", "w") as f:
        json.dump(links, f, indent=1)
    print(f"moved {len(links)} out-of-tree symlinks to eval/.tsb_symlinks.json")
PY
cp "$here/oracle_run.py" "$here/oracle_branches.json" "$here/prepare_workspace_bin.sh" eval/
cat > eval/run.sh <<'EOF'
#!/usr/bin/env bash
cd /workspace
exec python3 /workspace/eval/oracle_run.py
EOF
chmod +x eval/run.sh
