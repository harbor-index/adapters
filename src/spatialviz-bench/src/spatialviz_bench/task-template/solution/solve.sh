#!/bin/bash
set -euo pipefail

# The reference option in the reply format the original prompt asks for.
cat > {answer_path} <<'{delimiter}'
<think>The reference answer of the benchmark.</think>
<answer>{answer}</answer>
{delimiter}
