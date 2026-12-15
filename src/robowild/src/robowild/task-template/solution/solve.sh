#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -s trajectory.json ]; then
    echo "Oracle unavailable. No trajectory is packaged for this setup. Generate or record this setup and regenerate with --trajectory." >&2
    exit 1
fi
mkdir -p /logs/artifacts
cp trajectory.json /logs/artifacts/trajectory.json
