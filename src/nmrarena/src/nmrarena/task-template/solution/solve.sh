#!/bin/bash
set -euo pipefail

mkdir -p "$(dirname {response_path})"
cat > {response_path} <<'{delimiter}'
{reference_response}
{delimiter}
