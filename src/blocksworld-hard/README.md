# Blocksworld Hard → Harbor


## Overview

The released 110-instance PDDL planning dataset from *A Systematic Evaluation of the Planning and Scheduling Abilities of the Reasoning Model o1*. This is not the 600-instance natural-language Blocksworld dataset.

Source: [https://github.com/karthikv792/LLMs-Planning](https://github.com/karthikv792/LLMs-Planning), pinned at `fc638a1aff7df3fe7a1a1d289fa2c04cc24dc284`. License: MIT.
The adapter generates all 110 released test tasks with stable IDs. It adds a file-output instruction for terminal agents and runs grading in a separate container.

## What is Blocksworld Hard?

The prompt is reconstructed from `per_instance_output_pddl` in `llm_planning_analysis/back_prompting_parallel.py`. The domain and all 110 problem files are unchanged. Reference plans come from `instances/blocksworld_hard/info.json`. The verifier builds the upstream bundled VAL and uses its `Plan valid` criterion, accepting any valid plan rather than requiring the reference plan.

## Adapter Features

- Required CLI flags: `--output-dir`, `--limit`, `--overwrite`, and `--task-ids`.
- `--source-dir` accepts a local checkout at the pinned revision; otherwise the adapter checks out that revision in a temporary directory.
- `--split parity` selects every tenth source instance (11 tasks), preserving upstream order.
- Agent images contain no hidden labels or solutions. Harbor collects only `/app/plan.txt` for the independent verifier.
- Oracle scripts copy the generated reference answer into the same output file agents use.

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

After the Harbor team publishes the dataset, the registry command will be:

```bash
harbor run -d planbench/blocksworld-hard -a oracle
```

This dataset is not yet published. During development, run from the adapters repository root:

```bash
harbor run -p datasets/blocksworld-hard -a oracle
harbor run -p datasets/blocksworld-hard -a nop
```

From this adapter directory, `harbor run -c run_blocksworld-hard.yaml` runs the local oracle dataset.

## Usage: Create Task Directories

```bash
cd src/blocksworld-hard
uv sync --locked
uv run blocksworld-hard --output-dir ../../datasets/blocksworld-hard
uv run blocksworld-hard --split parity --output-dir ../../datasets/blocksworld-hard-parity
```

Use `--source-dir /path/to/upstream` to avoid a download, `--limit 5` for a smoke test, and `--task-ids <id> ...` for particular tasks. Existing task directories are only replaced with `--overwrite`.

## Comparison with Original Benchmark (Parity)

Codex CLI 0.118.0 ran all 110 tasks three times per side with `gpt-6-luna`, low reasoning effort, web search disabled, and a 1,800-second timeout. The original and Harbor runs used identical task prompts and a shared agent image with one CPU and 2 GiB of memory.

[Original-side runner and reproduction instructions](https://github.com/Chenghao-Zhang/LLMs-Planning/tree/c73e513ed0a605567216832c12857d4d8b762aa4/harbor_parity).

Prepare the independent original cohort and build the shared image from the linked runner revision:

```bash
git clone https://github.com/Chenghao-Zhang/LLMs-Planning.git planbench-parity
cd planbench-parity
git checkout c73e513ed0a605567216832c12857d4d8b762aa4
python harbor_parity/prepare.py --split full --output-dir inputs
docker build --build-arg CODEX_VERSION=0.118.0 \
  -t planning-parity-codex:0.118.0-matched harbor_parity
python harbor_parity/run_codex.py --inputs inputs/inputs.json \
  --output-dir original-run-1 --image planning-parity-codex:0.118.0-matched \
  --codex-version 0.118.0 --model gpt-6-luna --reasoning-effort low \
  --web-search disabled --answer-file plan.txt --timeout 1800
```

Set API credentials in the process environment and use a fresh output directory for each round. The archived driver records provider rate-limit attempts separately and retries them. A completed trial with a missing or invalid plan scores zero.

### Full-cohort results

All 110 tasks were evaluated three times per side. Original run scores were 63/110, 68/110, and 74/110 (57.27%, 61.82%, 67.27%); Harbor scores were 71/110, 67/110, and 61/110 (64.55%, 60.91%, 55.45%).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| Codex CLI 0.118.0 | gpt-6-luna (low) | Accuracy | 3 per side | 110 of 110 | 62.12% ± 2.89 pp | 60.30% ± 2.64 pp |

Harbor's mean is 1.82 percentage points lower. The run ranges overlap (original 57.27–67.27%; Harbor 55.45–64.55%), meeting the documented parity range criterion. All 660 attempts completed without execution exceptions. Original trials saved 320/330 plan files; Harbor saved 316/330. Normal completions with missing files score zero and were not retried.

Independent upstream regrading agreed with all 330 Harbor scores. All 330 paired initial sessions matched in configuration and prompts apart from execution dates in 108 pairs. Per-task results retain disagreement between sides: eight tasks failed all Harbor runs while passing at least one original run, and nine showed the reverse. Aggregate range overlap does not imply identical answers or outcomes on each task.

The original runs used runner revision `b8ac2215a523951564ea3d6c244fb7f5c3d89883`. The reproduction command above includes the subsequent upstream plan extraction fix. Across 636 saved plans the fix changed 23 validator inputs and zero verdicts. The other 24 trials had no saved plan.

[Run evidence and regrading report](https://huggingface.co/datasets/Yuxi-Cheng/blocksworld-hard-parity-evidence/tree/022087f81aab48a1b3bf1ab001b009dbb6d610e3/adapters/blocksworld-hard) · [Adapter PR](https://github.com/harbor-index/adapters/pull/68) · [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/316)

## Notes & Caveats

- No test tasks are excluded.
- The added instruction is `Save your answer to /app/plan.txt.` Apply it identically on the original side during parity.
- This adapter exposes the initial zero-shot PDDL planning task to a terminal agent. It does not reproduce the upstream multi-round LLM-Modulo feedback loop. Parity must compare the same terminal agent on both sides, not claim equality with historical model-call or backprompting results.
- Reference solutions and all grading dependencies are unavailable during ordinary agent execution.
- Harbor oracle: 110/110 tasks pass with zero exceptions. No-op controls: 3/3 return zero. Five additional VAL positive/negative controls pass. Independent original-side preparation matches all 110 prompts, domains, and problems exactly; its VAL scorer passes all 110 reference plans and rejects all 110 missing answers. Raw job summaries and the input audit are under `validation/`.

## Installation / Prerequisites

Python 3.12+, `uv`, Git, Docker with Compose, and Harbor 0.27.0 (the development runtime). Run `uv tool install harbor` if needed. Docker builds require network access to install dependencies and compile the upstream VAL sources.

## Troubleshooting

- A revision mismatch means `--source-dir` is not checked out at the revision above.
- An existing output task requires `--overwrite` or a fresh output directory.
- A missing answer receives reward zero. Build failures and verifier crashes must be investigated as infrastructure errors.
- Inspect `jobs/<job>/<trial>/verifier/` and the trial exception when a run fails.

## Citation

See the upstream repository for the original BibTeX citation. Valmeekam, Stechly, Gundawar, and Kambhampati. A Systematic Evaluation of the Planning and Scheduling Abilities of the Reasoning Model o1. TMLR, 2025.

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

Original benchmark authors are credited in each generated `task.toml`.
Initial Harbor adaptation: Chenghao Zhang. Continued adaptation and validation: Yuxi Cheng.
