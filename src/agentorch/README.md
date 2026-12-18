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
uv run python -m agentorch.summarize /absolute/path/to/harbor/job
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

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| Pending | Pending | Orchestration accuracy | Pending | Pending | Pending | Pending |

Parity is pending maintainers' confirmation of model access and run settings.
Use the same SOP IDs, model, and decoding settings on both sides. The Harbor
parity agent should send the generated `system.txt` and `user.txt` as one
model request and save the response as `plan.json`. Run the canonical Global
harness from the pinned upstream checkout.

```bash
export PYTHONPATH=benchmark
uv run --python 3.12 --with jsonschema==4.26.0 python -m evaluation.full_eval \
  --run-name harbor-parity --backend simulated --model "compat:$MODEL_ID" \
  --modes plan_execute --variants all --ids $PARITY_RECIPE_IDS
```

The endpoint and credential come from upstream's `LOCAL_LLM_BASE_URL` and
`LOCAL_LLM_API_KEY` settings. Keep each repetition in a fresh run directory.

## Notes & Caveats

- The scope is Global. Step-by-Step, Local, and Replan use different protocols.
- The upstream Global scripted control reached 0.74413 mean orchestration
  accuracy over 3,220 variants. Only 334 of the 650 SOPs reached 1.000 on
  every variant in that run. The adapter keeps the full corpus and reports
  the native scores. The reference generator omits explicit nulls for four
  optional arguments that the simulator treats as missing. The public schema
  rejects those values when supplied as nulls. The oracle uses the same
  submission parser and scorer as a model.
- The offline Docker oracle finished all 650 SOPs and 3,220 variants. Mean
  orchestration accuracy was 0.73134 across variants and 0.74450 across SOPs.
  All variants scored 1.000 in 265 SOPs. The public parser rejected reference
  plans covering 22 variants. The results matched standard Harbor Docker
  trials on all five accuracy metrics for all 133 overlapping variants.
- The Hugging Face data card lists Apache-2.0. The pinned Workato source
  checkout has no repository-wide license file. This contribution contains
  adapter code only. It leaves dataset publication pending confirmation of
  redistribution terms.
- The verifier allows up to ten minutes per SOP. AgentOrch's runtime order
  diagnostics can take several minutes to evaluate a long reference trace.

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
