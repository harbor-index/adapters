# AgentOrch Harbor adapter

## Overview

This adapter covers the Global workflow track of AgentOrch. It generates 650
Harbor tasks, one per standard operating procedure (SOP), and evaluates each
submission on all of that SOP's runtime variants. The pinned benchmark
manifest lists 3,220 variants.

## What is AgentOrch?

AgentOrch measures how well a model can automate enterprise workflows using
simulated connectors. In the Global track, the model builds one symbolic
workflow before seeing any runtime inputs. The benchmark runs that same
workflow against each variant and checks the execution trace, connector side
effects, and terminal output. [Paper](https://arxiv.org/abs/2610.33375) ·
[Upstream repository](https://github.com/workato-devs/AgentOrch)

## Adapter Features

- Generates the system and user prompt with the upstream planner and adds
  Harbor instructions for submitting the response in `/workspace/plan.json`.
- Uses the upstream parser, validator, simulator, and scorer in the verifier.
  The agent image contains only the public prompts and its Python environment.
  Harbor uploads the verifier fixtures and oracle solution during their
  respective phases.
- Records all five upstream accuracy metrics and each variant's result. The
  default Harbor reward is the mean orchestration accuracy for that SOP.

## Generated Task Structure

```text
agentorch-<recipe-id>/
├── task.toml
├── instruction.md
├── environment/
│   ├── Dockerfile
│   ├── system.txt
│   └── user.txt
├── solution/
│   ├── plan.json
│   └── solve.sh
└── tests/
    ├── evaluate.py
    ├── fixtures.tar.gz
    ├── runtime.tar.gz
    ├── task.json
    └── test.sh
```

## Run Evaluation / Harness

Run the generated dataset locally from the adapters repository root.

```bash
uvx --from harbor==0.29.0 harbor run -c src/agentorch/run_agentorch.yaml
uvx --from harbor==0.29.0 harbor run -p datasets/agentorch -a nop
```

Harbor reports the mean across SOPs. The paper averages across variants, which
weights each SOP by its variant count. Use the variant report from a completed
Harbor job to reproduce the paper's aggregation.

```bash
cd src/agentorch
uv run python -m agentorch.summarize /absolute/path/to/harbor/job \
  --dataset-dir /absolute/path/to/generated/dataset
```

## Usage: Create Task Directories

Prepare a local upstream checkout before generating the dataset.

```bash
git clone https://github.com/workato-devs/AgentOrch.git /tmp/AgentOrch
git -C /tmp/AgentOrch checkout bd503b9f9f6cfc5d897ca8372d829cbfe5d06ffe
cd /tmp/AgentOrch
uv run --python 3.12 --with huggingface_hub==1.22.0 \
  python scripts/download_data.py --only benchmark
```

Generate tasks from the adapter package within the adapters repository.

```bash
cd src/agentorch
uv run agentorch --benchmark-dir /tmp/AgentOrch --output-dir ../../datasets/agentorch
```

Use `--limit N` for a smoke set, `--task-ids` followed by space-separated
recipe IDs for a fixed selection, and `--overwrite` to regenerate existing
tasks. The generator accepts only the pinned upstream Git revision.
`--split parity` selects 40 SOPs and their 194 variants. Selection is
proportional across the five upstream workflow structure categories, using
largest-remainder allocation and SHA-256 ordering with the
`agentorch-global-parity-v1` prefix. `--split sanity` takes eight of those
SOPs, with at least one from each category. The selected IDs are committed in
`cohorts.json`.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| agentorch-global@0.1.0 | deepseek-v4-1-flash-261214 | Orchestration accuracy | 3 | 40 SOPs / 194 variants | 0.307045 ± 0.020926 | 0.300515 ± 0.026637 |

The original and Harbor run-score ranges overlap. The
[per-run results](parity_experiment.json) include the variant-weighted means
and sample standard errors for all five metrics. The native runner calls the
pinned AgentOrch Global planner and evaluator. The Harbor agent sends the
generated system and user prompts from the host and saves the returned
workflow in `/workspace/plan.json`. Each side makes its own request for every
SOP and grades the resulting workflow across all its variants.
Both runners use the same Chat Completions request schema, temperature of
zero and 4,096 output tokens. Set `AGENTORCH_API_BASE` to the approved API
root and provide `AGENTORCH_API_KEY` in the host environment. When the provider
uses a distinct response ID, set `AGENTORCH_SERVED_MODEL` to that approved ID.
For DeepSeek V4.1 Flash on PP API, set `AGENTORCH_REASONING_EFFORT=none`
on both sides to reserve the completion budget for the submitted workflow.

Run both sides from `src/agentorch` with a fresh run name for each repetition.
Start with the sanity split, complete one paired parity round and inspect both
results before starting the other two rounds. For the full cohort, replace
`sanity` with `parity` in the commands and use a distinct job and run name
for each of the three pairs.

```bash
uv run agentorch --benchmark-dir /tmp/AgentOrch --split sanity
uv run python -m agentorch.original --benchmark-dir /tmp/AgentOrch \
  --split sanity --model "$MODEL_ID" --run-name agentorch-sanity-native \
  --output ../../jobs/agentorch-sanity-native
uv run --with harbor==0.29.0 harbor run -p ../../datasets/agentorch-sanity \
  -a agentorch.parity_agent:AgentOrchGlobalAgent -m "$MODEL_ID" \
  --jobs-dir ../../jobs --job-name agentorch-sanity-harbor -n 2
uv run python -m agentorch.summarize ../../jobs/agentorch-sanity-harbor \
  --dataset-dir ../../datasets/agentorch-sanity
```

An invalid workflow contributes a zero on both sides. Preserve provider or
grader infrastructure failures in the attempt ledger and recover missing
slots before comparing complete run means. Report the raw run arrays and
sample standard error of the variant-weighted scores. The native runner
records request hashes, served model IDs and token counts per SOP.

## Notes & Caveats

- The scope is Global. Step-by-Step, Local, and Replan use different protocols.
- The upstream Global scripted control reached 0.74413 mean orchestration
  accuracy over 3,220 variants. Only 334 of the 650 SOPs reached 1.000 on
  every variant in that run. The adapter keeps the full corpus and reports
  the native scores. The reference generator omits explicit nulls for four
  optional arguments that the simulator treats as missing. The public schema
  rejects those values when supplied as nulls. The oracle uses the same
  submission parser and scorer as a model.
- The [standard Harbor oracle](validation/standard-oracle.json) finished
  all 650 SOPs and 3,220 variants with zero trial errors. Mean orchestration
  accuracy was 0.73134 across variants and 0.74450 across SOPs. All variants
  scored 1.000 in 265 SOPs. The public parser rejected reference plans covering
  22 variants. All five metrics matched the independent offline Docker control
  on all 3,220 variants.
- The [standard Harbor nop control](validation/standard-nop.json) finished
  all 650 SOPs and 3,220 variants with zero trial errors. All five metrics
  were zero across the corpus.
- The [per-SOP oracle comparison](validation/oracle-comparison.csv) covers the
  same inventory. The mean differed in 95 SOPs. Of those, 94 changed when
  optional nulls were omitted from the reference plan, and one reference plan
  was rejected by the model-side parser. The upstream Global scripted control
  fell below 1.0 on 316 SOPs. It is one reference baseline, and does not
  establish the highest achievable reward.
- The Hugging Face data card lists Apache-2.0. The pinned Workato source
  checkout has no repository-wide license file. This contribution contains
  adapter code only. It leaves dataset publication pending confirmation of
  redistribution terms.
- The verifier allows up to ten minutes per SOP. AgentOrch's runtime order
  diagnostics can take several minutes to evaluate a long reference trace.
- Harbor runs the verifier in a separate, offline container. Only
  `/workspace/plan.json` is transferred from the agent workspace.

## Installation / Prerequisites

Git, uv, Python 3.12, and a Docker daemon. The Docker image installs the pinned
upstream `jsonschema` dependency. The verifier uses simulated connectors offline
and requires no provider key.

## Troubleshooting

Regenerate with `--overwrite` after updating the adapter. If generation reports
a missing fixture, repeat the upstream download with `--only benchmark`.
Inspect `verifier/variants.json` for per-variant scores and
`verifier/test-stdout.txt` for a verifier exception.

## Citation

```bibtex
@misc{liu2026agentorch,
  title        = {AgentOrch: How Close Can Global Orchestration Come to Step-by-Step Interaction?},
  author       = {Liu, Zijie and Huang, Qi Yang and Duan, Jinhao and Lee, Yueh Che
                  and Joseph, Thomas A. and Turner, Zayne and Seligman, Adam
                  and Chen, Tianlong and Xu, Zhaozhuo},
  year         = {2026},
  eprint       = {2610.33375},
  archivePrefix = {arXiv}
}
```

## Authors & Contributions

Zijie Liu, Qi Yang Huang, Jinhao Duan, Yueh Che Lee, Thomas A. Joseph, Zayne
Turner, Adam Seligman, Tianlong Chen, and Zhaozhuo Xu authored AgentOrch.
Jiayu Chang contributed the Harbor adaptation.
