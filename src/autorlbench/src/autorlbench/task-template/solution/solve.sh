#!/bin/bash
set -euo pipefail

mkdir -p "$(dirname {answer_path})"
cp "$(dirname "$0")/oracle.md" {answer_path}
