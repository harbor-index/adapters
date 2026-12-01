#!/bin/bash
set -euo pipefail
shopt -s dotglob nullglob

suite="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd -- {{WORKDIR}}
export PYTHONPATH="$PWD${PYTHONPATH:+:$PYTHONPATH}"
export TEST_DIR="${TEST_DIR:-/tests}"
scratch="$(mktemp -d /tmp/testprism-oracle.XXXXXX)"
targets=()
backup_count=0

cleanup() {
    local status=$? index target
    trap - EXIT
    set +e
    for ((index=${#targets[@]} - 1; index >= 0; index--)); do
        target="${targets[index]}"
        rm -rf -- "$target" || status=2
        if [ -e "$scratch/$index" ] || [ -L "$scratch/$index" ]; then
            mv -- "$scratch/$index" "$target" || status=2
        fi
    done
    rm -rf -- "$scratch"
    exit "$status"
}
trap cleanup EXIT

stage() {
    local source="$1" target="$2"
    mkdir -p -- "$(dirname -- "$target")"
    if [ -e "$target" ] || [ -L "$target" ]; then
        mv -- "$target" "$scratch/$backup_count"
    fi
    targets+=("$target")
    backup_count=$((backup_count + 1))
    cp -a -- "$source" "$target"
}

tar -xf "$suite/reference.tar" -C "$scratch"
reference="$scratch/reference"
for source in "$reference/tests/"*; do
    stage "$source" "$TEST_DIR/${source##*/}"
done
stage "$reference/runner.sh" "$TEST_DIR/run-tests.sh"
source "$reference/install.sh"

# Keep a complete log separate from the terminal pane and its scrollback.
set +e
bash "$TEST_DIR/run-tests.sh" 2>&1 | tee "$scratch/runner.log"
statuses=("${PIPESTATUS[@]}")
set -e
if [ "${statuses[1]}" -ne 0 ]; then
    exit 2
fi
python3 -I -S -B "$reference/result.py" "$reference/results.json" "$scratch/runner.log" "${statuses[0]}"
