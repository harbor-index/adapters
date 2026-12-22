# ACPBench-Hard → Harbor Adapter

## Overview

This adapter converts [ACPBench-Hard](https://github.com/IBM/ACPBench) into Harbor tasks for planning evaluation.

- **Source dataset:** [ACPBench-Hard](https://github.com/IBM/ACPBench), generative test split
- **Pinned revision:** `c93f61c31efb63fa662bcc24d27c15556d319710`
- **Adapted size:** 1,040 tasks across eight reasoning categories and thirteen planning domains
- **Metric:** Accuracy

During parity runs, Codex CLI writes its response to `/app/answer.txt`. Harbor collects the file and runs the benchmark scorer in a separate verifier environment.

## What is ACPBench-Hard?

Prompts use the upstream `configs/tasks/acp_gen_chat` templates and their first two few-shot examples. The upstream generative parser, evaluator classes, grammar, and planning utilities are copied verbatim under `tests/upstream/`. Each task scores one answer with the original evaluator; overall accuracy is the mean of task rewards. Reference answers are rendered from annotations; justification answers remove the annotated single action occurrence or consecutive pair from the original plan.

## Adapter Features

- Generates one Harbor task per ACPBench-Hard test instance.
- Keeps reference solutions out of the agent image.
- Collects `/app/answer.txt` for scoring in the verifier environment.
- Includes an oracle script that writes the reference solution to the same path.

## Generated Task Structure

```text
acpbench-hard/
  <task-id>/
    instruction.md
    task.toml
    environment/Dockerfile
    solution/solve.sh
    solution/answer.txt
    tests/Dockerfile
    tests/test.sh
    tests/verify.py
```

Tests also contain the trusted upstream problem data and evaluator source.

## Run Evaluation / Harness

Run the generated tasks from the adapters repository root:

```bash
harbor run -p datasets/acpbench-hard -a oracle
harbor run -p datasets/acpbench-hard -a nop
```

From this adapter directory, `harbor run -c run_acpbench-hard.yaml` runs the local oracle dataset.

For model evaluation, point `PARITY_TASKS` to the matched-image task copies and `CODEX_CONFIG` to the provider configuration used by the original runner. Use a separate job for each round.

```bash
harbor run -p "$PARITY_TASKS" -a codex -m openai/gpt-6-luna \
  --ak version=0.118.0 --ak config="$CODEX_CONFIG" \
  --ak reasoning_effort=low --ak web_search=disabled
```

## Usage: Create Task Directories

From the adapters checkout, generate the benchmark tasks with:

```bash
cd src/acpbench-hard
uv sync --locked
uv run acpbench-hard --output-dir ../../datasets/acpbench-hard
uv run acpbench-hard --split parity --output-dir ../../datasets/acpbench-hard-parity
```

Supported options include:

- `--overwrite` — replace existing generated tasks
- `--limit N` — generate a small sample
- `--task-ids ...` — generate selected task IDs
- `--source-dir PATH` — use a local upstream checkout
- `--split parity` — generate the deterministic 104-task subset

## Comparison with Original Benchmark (Parity)

Both sides used Codex CLI 0.118.0 with low reasoning effort, web search disabled and a 1,800-second timeout. The original runner and Harbor received matching task prompts. Results are mean +/- sample SEM across three runs per side.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| codex@0.118.0 | gpt-6-luna | Accuracy (%) | 3 | 104 tasks (10%) | 39.42% +/- 1.47% | 39.74% +/- 0.85% |

Within each of the eight categories, the parity subset takes every tenth task in upstream order, yielding 13 tasks per category and 104 tasks per run. Repeat the Harbor invocation above and use a fresh original-side output directory for each round.

Original-side reproduction:

```bash
git clone https://github.com/Chenghao-Zhang/ACPBench.git acpbench-parity
cd acpbench-parity
git checkout 2ec9486daf4747444832aa952aaee2935e9260e1
python harbor_parity/prepare.py --split parity --output-dir inputs
docker build --build-arg CODEX_VERSION=0.118.0 \
  -t planning-parity-codex:0.118.0-matched harbor_parity
python harbor_parity/run_codex.py --inputs inputs/inputs.json \
  --output-dir original-run-1 --image planning-parity-codex:0.118.0-matched \
  --codex-version 0.118.0 --model gpt-6-luna --reasoning-effort low \
  --web-search disabled --answer-file answer.txt --timeout 1800
```

## Notes & Caveats

- The verifier uses `kstar-planner==1.6.0` for the result fields required by the upstream scorer.
- Both parity runners append `Save your answer to /app/answer.txt.` after the final question.
- The full Harbor oracle run passed all 1,040 tasks with zero exceptions.
- [Parity and oracle artifacts (oBluemist)](https://huggingface.co/datasets/oBluemist/acpbench-hard-parity-evidence/tree/46e52155bb12775434ad97b390c302cb065fe2d6/adapters/acpbench-hard)
- [Dataset PR #317](https://github.com/harbor-framework/harbor-datasets/pull/317)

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
@inproceedings{kokel2026acphard,
  author       = {Harsha Kokel and
                  Michael Katz and
                  Kavitha Srinivas and
                  Shirin Sohrabi},
  title        = {{ACPBench Hard}: Unrestrained Reasoning about Action, Change, and Planning},
  booktitle    = {{ICLR}},
  publisher    = {OpenReview.net},
  year         = {2026}
}
```

## Authors & Contributions

Chenghao Zhang developed the Harbor adapter.

## Acknowledgement

We thank the ACPBench authors for releasing the benchmark and evaluation code.
