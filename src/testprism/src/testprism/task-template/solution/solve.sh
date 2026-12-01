#!/bin/bash
set -euo pipefail

solution_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd -- {{WORKDIR}}
staging="$(mktemp -d .testprism-oracle.XXXXXX)"
trap 'rm -rf -- "$staging"' EXIT
cp -a -- "$solution_dir/agent-tests/." "$staging/"
chmod +x "$staging/run-tests.sh"
if [ -e agent-tests ] || [ -L agent-tests ]; then
    mv -- agent-tests "$staging.previous"
fi
if ! mv -- "$staging" agent-tests; then
    if [ -e "$staging.previous" ] || [ -L "$staging.previous" ]; then
        mv -- "$staging.previous" agent-tests
    fi
    exit 1
fi
rm -rf -- "$staging.previous"
