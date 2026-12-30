#!/bin/sh
set -eu
# A local smoke run may supply a disposable work directory.
workdir=${1:-/work}
cp "$(dirname "$0")/proof.lean" "$workdir/@@file@@"
