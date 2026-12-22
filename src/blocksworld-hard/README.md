# PlanBench-Hard → Harbor Adapter

## Overview

This adapter converts the upstream [Blocksworld Hard](https://github.com/karthikv792/LLMs-Planning) into Harbor tasks for planning evaluation.

- **Source dataset:** [PlanBench-Hard](https://github.com/karthikv792/LLMs-Planning), Blocksworld Hard instances
- **Pinned revision:** `fc638a1aff7df3fe7a1a1d289fa2c04cc24dc284`
- **Adapted size:** 110 released PDDL planning problems
- **Metric:** Plan validity (accuracy)

During parity runs, Codex CLI writes its response to `/app/plan.txt`. Harbor collects the file and runs the benchmark scorer in a separate verifier environment.

## What is PlanBench-Hard?

The prompt is reconstructed from `per_instance_output_pddl` in `llm_planning_analysis/back_prompting_parallel.py`. The domain and all 110 problem files are unchanged. Reference plans come from `instances/blocksworld_hard/info.json`. The verifier builds the upstream bundled VAL and uses its `Plan valid` criterion, accepting any valid plan rather than requiring the reference plan.

## Adapter Features

- Generates one Harbor task per released PDDL problem.
- Keeps reference solutions out of the agent image.
- Collects `/app/plan.txt` for scoring in the verifier environment.
- Includes an oracle script that writes the reference solution to the same path.

## Generated Task Structure

```text
blocksworld-hard/
  <task-id>/
    instruction.md
    task.toml
    environment/Dockerfile
    solution/solve.sh
    solution/plan.txt
    tests/Dockerfile
    tests/test.sh
    tests/verify.py
```

Tests also contain the trusted upstream problem data.

## Run Evaluation / Harness

Run the generated tasks from the adapters repository root:

```bash
harbor run -p datasets/blocksworld-hard -a oracle
harbor run -p datasets/blocksworld-hard -a nop
```

From this adapter directory, `harbor run -c run_blocksworld-hard.yaml` runs the local oracle dataset.

For model evaluation, point `PARITY_TASKS` to the matched-image task copies and `CODEX_CONFIG` to the provider configuration used by the original runner. Use a separate job for each round.

```bash
harbor run -p "$PARITY_TASKS" -a codex -m openai/gpt-6-luna \
  --ak version=0.118.0 --ak config="$CODEX_CONFIG" \
  --ak reasoning_effort=low --ak web_search=disabled
```

## Usage: Create Task Directories

From the adapters checkout, generate the benchmark tasks with:

```bash
cd src/blocksworld-hard
uv sync --locked
uv run blocksworld-hard --output-dir ../../datasets/blocksworld-hard
uv run blocksworld-hard --split parity --output-dir ../../datasets/blocksworld-hard-parity
```

Supported options include:

- `--overwrite` — replace existing generated tasks
- `--limit N` — generate a small sample
- `--task-ids ...` — generate selected task IDs
- `--source-dir PATH` — use a local upstream checkout
- `--split parity` — generate the deterministic 11-task subset (the formal experiment used all 110 tasks)

## Comparison with Original Benchmark (Parity)

Both sides used Codex CLI 0.118.0 with low reasoning effort, web search disabled and a 1,800-second timeout. The original runner and Harbor received matching task prompts. Results are mean +/- sample SEM across three runs per side.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| codex@0.118.0 | gpt-6-luna | Accuracy (%) | 3 | 110 tasks (100%) | 62.12% +/- 2.89% | 60.30% +/- 2.64% |

All 110 instances were evaluated in every run. Repeat the Harbor invocation above and use a fresh original-side output directory for each round.

Original-side reproduction:

```bash
git clone https://github.com/Chenghao-Zhang/LLMs-Planning.git planbench-parity
cd planbench-parity
git checkout d9a916e93582bef25b3500b744f07cf2a812c074
python harbor_parity/prepare.py --split full --output-dir inputs
docker build --build-arg CODEX_VERSION=0.118.0 \
  -t planning-parity-codex:0.118.0-matched harbor_parity
python harbor_parity/run_codex.py --inputs inputs/inputs.json \
  --output-dir original-run-1 --image planning-parity-codex:0.118.0-matched \
  --codex-version 0.118.0 --model gpt-6-luna --reasoning-effort low \
  --web-search disabled --answer-file plan.txt --timeout 1800
```

```bash
make -C planner_tools/VAL clean
make -C planner_tools/VAL -j2 validate CXXFLAGS="-O2 -std=c++11 -Iinclude -Isrc/Parser"
python harbor_parity/score.py --inputs inputs/inputs.json --answers-dir original-run-1 \
  --validate "$PWD/planner_tools/VAL/validate" --output original-run-1-scores.json
```

## Notes & Caveats

- The added instruction is `Save your answer to /app/plan.txt.` Apply it identically on the original side during parity.
- The adapter evaluates the initial zero-shot PDDL planning task. The upstream multi-round feedback loop is outside this evaluation.
- The full Harbor oracle run passed all 110 tasks with zero exceptions.
- [Parity and oracle artifacts (Yuxi-Cheng)](https://huggingface.co/datasets/Yuxi-Cheng/blocksworld-hard-parity-evidence/tree/022087f81aab48a1b3bf1ab001b009dbb6d610e3/adapters/blocksworld-hard)
- [Dataset PR #316](https://github.com/harbor-framework/harbor-datasets/pull/316)

## Installation / Prerequisites

- Python 3.12+
- `uv` and Git
- Harbor CLI (`uv tool install harbor`)
- Docker
- Provider credentials for model parity runs

## Troubleshooting

If a trial fails, inspect its verifier logs under `jobs/<job>/<trial>/verifier/`.

## Citation

```bibtex
@article{valmeekam2025a,
title={A Systematic Evaluation of the Planning and Scheduling Abilities of the Reasoning Model o1},
author={Karthik Valmeekam and Kaya Stechly and Atharva Gundawar and Subbarao Kambhampati},
journal={Transactions on Machine Learning Research},
issn={2835-8856},
year={2025},
url={https://openreview.net/forum?id=FkKBxp0FhR},
note={}
}
```

## Authors & Contributions

 Yuxi Cheng developed the Harbor adaptation. 

## Acknowledgement

We thank the PlanBench authors for releasing the benchmark and evaluation code.
