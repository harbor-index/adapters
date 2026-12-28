#!/usr/bin/env bash
set -euo pipefail
handoff=/codeclash/evidence
rm -f "$handoff/unsubmitted-task.json"
source_bundle="$(dirname "$0")/reference-submission.json"
if [[ ! -s "$source_bundle" ]]; then
  echo 'No competitive reference program is packaged for this descriptor.' >&2
  exit 2
fi
install -m 0644 "$source_bundle" "$handoff/reference-submission.tmp"
mv "$handoff/reference-submission.tmp" "$handoff/reference-submission.json"
