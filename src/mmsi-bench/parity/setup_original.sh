#!/usr/bin/env bash
# Set up the official MMSI-Bench harness (its VLMEvalKit copy) at a pinned commit.
# Usage: setup_original.sh <workdir> <path to MMSI_bench.tsv>
set -euo pipefail
# An absolute path without GNU-only realpath -m (macOS has BSD realpath).
WORKDIR=$(python3 -c 'import os, sys; print(os.path.realpath(sys.argv[1]))' "$1")
TSV=$2
COMMIT=13e58a2b8b30d880d7e8a1e4a6aa1c0feda94cac
TSV_MD5=c473f72a345f616fa68a628580b573b6

mkdir -p "$WORKDIR"
if [ ! -d "$WORKDIR/mmsi-bench/.git" ]; then
    git init -q "$WORKDIR/mmsi-bench"
    git -C "$WORKDIR/mmsi-bench" remote add origin https://github.com/openrobotlab/mmsi-bench.git
fi
git -C "$WORKDIR/mmsi-bench" fetch -q --depth 1 origin "$COMMIT"
git -C "$WORKDIR/mmsi-bench" checkout -q --detach "$COMMIT"

# Upstream names no Python version; Pillow 13.0.0 needs 3.11 or later, and
# 3.12 matches the Harbor side.
uv venv -q --allow-existing --python 3.12 "$WORKDIR/venv"
PY="$WORKDIR/venv/bin/python"
# CPU builds are enough: the harness only calls the API for OpenAI models.
uv pip install -q --python "$PY" torch torchvision --index-url https://download.pytorch.org/whl/cpu
uv pip install -q --python "$PY" -e "$WORKDIR/mmsi-bench" pillow==13.0.0

# The harness names the file after its download URL and skips the download
# when the MD5 matches.
mkdir -p "$WORKDIR/LMUData"
cp "$TSV" "$WORKDIR/LMUData/MMSI_bench.tsv"
echo "$TSV_MD5  $WORKDIR/LMUData/MMSI_bench.tsv" | md5sum -c --quiet -
echo "Official harness ready in $WORKDIR"
