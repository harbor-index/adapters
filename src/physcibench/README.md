# PhySciBench → Harbor Adapter

## Overview

This adapter packages a **162-task filtered adaptation** of PhySciBench for Harbor. The generator supports 180 non-code-generation questions; the submitted 162-task scope excludes a further 18 questions identified during oracle validation. Parity uses **15 fixed tasks**, three per supported task type, with **three independent runs per side**.

| Material | Link |
|---|---|
| Adapter PR | [harbor-index/adapters#29](https://github.com/harbor-index/adapters/pull/29) |
| Generated dataset PR | [harbor-framework/harbor-datasets#374](https://github.com/harbor-framework/harbor-datasets/pull/374) |
| Shared parity review | [parity-experiments#367](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/367) |
| Fixed artifact snapshot | [Contributor HF dataset](https://huggingface.co/datasets/pluSstar/physcibench-parity-experiments/tree/4e2dff2cca44df4cde8ddc4b5e79efd7fe795e86/adapters/physcibench) |
| Original-side parity fork | [125jx/physci-deepresearch](https://github.com/125jx/physci-deepresearch/tree/feature/codex-agent-config) |

The proposed dataset ID is `physcibench/physcibench`, publication to the Harbor registry is pending.


## What is PhySciBench?

[PhySciBench](https://huggingface.co/datasets/littletreee/PhySciBench) contains 200 expert-curated physics and chemistry questions spanning six task types. It evaluates figure interpretation, synthesis across papers, structured extraction, scientific reasoning, experimental design, and code generation. The accompanying [paper](https://arxiv.org/abs/2606.18648) introduces DelveAgent; the adapter packages the benchmark tasks and scoring pipeline, rather than reimplementing DelveAgent.

Upstream source: [yigengjiang/physci-deepresearch](https://github.com/yigengjiang/physci-deepresearch).

| Task type | Original questions | Submitted adaptation | Parity tasks |
|---|---:|---:|---:|
| multimodal-qa | 39 | 38 | 3 |
| long-context-qa | 30 | 29 | 3 |
| structured-information-extraction | 40 | 40 | 3 |
| scientific-reasoning | 36 | 27 | 3 |
| experimental-design | 35 | 28 | 3 |
| code-generation | 20 | 0 | 0 |
| Total | 200 | 162 | 15 |

Parity results are reported for the 15-task subset as a whole.

## Adapter Features

- One Harbor task per upstream question, with stable names such as `physcibench/physci-091`.
- Preserves the selected question text, supporting files, reference answer, rubrics, and upstream score scale.
- Places supporting files under `/workspace/files/`; the agent writes its complete answer to `/workspace/response.txt`.
- Oracle solution copies the upstream reference answer. The evaluator returns the upstream raw score as a Harbor reward in [0, 1], and records the separate correctness flag.
- Preserves PhySciBench’s original scoring mechanism, with only minor adjustments to the output format requirements in certain judge prompts.
- Adds Codex support on the original-side fork for paired parity. No custom Harbor agent is required for the submitted Codex experiment.
- Supports `--output-dir`, `--upstream-dir`, `--data-dir`, `--limit`, `--overwrite`, and `--task-ids`.

To generate the 15 parity tasks, use the task IDs listed below. The current dataset PR includes only the filtered 162-task dataset.

## Generated Task Structure

```text
datasets/physcibench/
├── dataset.toml                 # Added for the published dataset proposal
├── README.md
└── physci-NNN/
    ├── task.toml                # Namespaced task ID, authors, resources, verifier env
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile
    │   ├── docker-compose.yaml  # Proxy forwarding where configured
    │   ├── requirements.txt
    │   └── files/
    ├── solution/
    │   ├── solve.sh
    │   └── reference.txt
    └── tests/
        ├── test.sh
        ├── verify.py
        ├── sample.json
        ├── UPSTREAM-LICENSE
        └── eval/                # Copied upstream scoring modules and templates
```

The adapter generator creates individual task directories. `dataset.toml` and the dataset-level README are added separately during dataset registration. Hidden grading/reference material is not copied into the agent Docker image by the Dockerfile.

## Run Evaluation / Harness

### Judge connection

Oracle runs can require an LLM judge. Set the endpoint and judge model explicitly; the predictor is configured separately in the parity YAML.

```bash
export OPENAI_BASE_URL="https://YOUR-ENDPOINT/v1"
export JUDGE_LLM_MODEL="YOUR-JUDGE-MODEL"
read -rsp 'API key: ' OPENAI_API_KEY
echo
export OPENAI_API_KEY
```

The API must support Responses for Codex and structured JSON output through Chat Completions for the judge.

### Current local execution

From `adapters/src/physcibench/`, use the generated local paths:

```bash
# One rubric-graded task; calls the configured judge.
harbor trial start -p datasets/physcibench/physci-091 -a oracle

# Filtered 162-task selection from a directory containing all 180 generated tasks.
harbor run -c config/run_physcibench_162.yaml -y

# Formal predictor configuration; use a fresh job name for each reproduction.
harbor run -c config/run_physcibench_15.yaml \
  --job-name physci15-gpt6sol-run1 -y
```

If using the exactly 162-task dataset directory proposed in dataset PR #374:

```bash
harbor run -p /path/to/harbor-datasets/datasets/physcibench -a oracle
```

Running these evaluation commands makes API calls where required; they are reproduction examples, not installation steps.

### Registry execution after publication

After the Harbor team publishes the proposed namespace and tag, the intended user-facing entry point is:

```bash
harbor run -d physcibench/physcibench@v1.0 -a oracle
```

This command has not yet been validated against a published registry release. The generator also needs no GPU for the oracle path; LLM prediction/judging use remote APIs.

## Usage: Create Task Directories

### Prepare the source and data

For parity reproduction use the contributor fork's committed source snapshot:

```bash
git clone https://github.com/125jx/physci-deepresearch.git
cd /path/to/physci-deepresearch
git checkout a60c5f510a99694aa5976f3e469bd143ee2f5a60
python -m pip install -r requirements.txt
python scripts/download.py --local-dir PhySciBench --with-files
```


### All 180 supported non-code questions

```bash
cd /path/to/adapters/src/physcibench
uv sync
uv run physcibench \
  --upstream-dir /path/to/physci-deepresearch \
  --data-dir /path/to/physci-deepresearch/PhySciBench \
  --output-dir datasets/physcibench
```

Default generation writes 180 tasks. `config/run_physcibench_162.yaml` filters them at runtime; default generation alone does not create the exact 162-task publication directory.

### Exactly 162 publication tasks

From the adapter directory, the following selects the fixed filtered scope through the existing generator:

```bash
python - <<'PY'
from pathlib import Path
import json
import subprocess

upstream = Path('/path/to/physci-deepresearch')
output = Path('/path/to/new-output/physcibench')
selection = json.loads(Path('config/physcibench_15_selection.json').read_text())
records = json.loads((upstream/'PhySciBench/physcibench.json').read_text())
excluded = set(selection['excluded_task_names'])
ids = sorted(row['id'] for row in records
             if row['type'] != 'code-generation' and row['id'] not in excluded)
assert len(ids) == len(set(ids)) == 162
assert not output.exists(), 'Choose a fresh output directory.'
subprocess.run([
    'uv', 'run', 'physcibench',
    '--upstream-dir', str(upstream),
    '--data-dir', str(upstream/'PhySciBench'),
    '--output-dir', str(output), '--task-ids', *ids,
], check=True)
PY
```

Create `dataset.toml` from the finalized task directory with `harbor init --dataset physcibench/physcibench`. Preserve the package-version fields generated by the installed compatible CLI; request registry tags separately in the PR.

### Fixed 15-task parity set

```bash
uv run physcibench \
  --upstream-dir /path/to/physci-deepresearch \
  --data-dir /path/to/physci-deepresearch/PhySciBench \
  --output-dir datasets/physcibench-parity15 \
  --task-ids physci-011 physci-101 physci-102 physci-018 physci-021 physci-022 \
    physci-051 physci-054 physci-060 physci-032 physci-041 physci-185 \
    physci-091 physci-174 physci-199
```

The selection algorithm and eligible/excluded IDs are recorded in [config/physcibench_15_selection.json](config/physcibench_15_selection.json). Task generation copies the supplied source's evaluator; use the intended scorer snapshot rather than silently substituting a different version.

## Comparison with Original Benchmark (Parity)

### Scope and configuration

The 15 fixed questions cover all five supported task types equally, using seed `20261201`. The sampling rate is **9.259259%** of the 162-task filtered adaptation. Equal allocation is not proportional sampling of the original benchmark.

| Setting | Original-side fork | Harbor side |
|---|---|---|
| Agent | Codex CLI 0.167.0 | Codex CLI 0.167.0 |
| Predictor | gpt-6-sol | gpt-6-sol |
| Reasoning effort | medium | medium |
| Native web search | disabled | disabled |
| Concurrent tasks | 1 | 1 |
| Agent timeout | 1800 seconds | 1800 seconds |
| Repetitions | 3 independent runs | 3 independent runs |
| Task count per run | 15 | 15 |
| Answer contract | local `response.txt` | `/workspace/response.txt` |
| Execution environment | host workspace | Docker container |
| Attempt/retry configuration | reproduced with `--max-retries 1` | `n_attempts: 1`; whole-trial retries 0 |

The stored agent metadata confirms `codex`, version `0.167.0`, and `gpt-6-sol`. Host/container differences, underlying retry behavior and effective tooling need to be read with the archived trajectories, not assumed identical from the table alone.

**Judge provenance:** command history near the formal run commands records `gpt-5.6-terra` at `https://discovery-api.intern-ai.org.cn/v1`.

### Recorded results

Average Score is on the 0–1 scale. Values are recomputed from the original per-task judgments and Harbor verifier outputs.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---:|---|---:|---:|
| codex@0.167.0 | gpt-6-sol | Average Score | 3 per side | 15 / 162 (9.259259%) | 0.422507 ± 0.014593 | 0.449469 ± 0.004489 |

| Run | Original Average Score | Harbor Average Score |
|---|---:|---:|
| 1 | 0.421873 | 0.440760 |
| 2 | 0.397553 | 0.455713 |
| 3 | 0.448093 | 0.451933 |
| Mean ± sample SEM | 0.422507 ± 0.014593 | 0.449469 ± 0.004489 |

For independent run averages `x_i`, `sample SEM = sqrt(sum((x_i - mean)^2) / (n * (n - 1)))`, with `n = 3` per side. Summaries show six decimals.

### Why the submitted predictor is gpt-6-sol

We also explored `deepseek-v4.1-flash`. In exploratory testing, the contributor observed much longer interaction trajectories and slower progress on some tasks: a task completed in approximately **12 tool-interaction turns** with `gpt-6-sol` could require approximately **70 turns** with DeepSeek. We therefore present the completed Codex / `gpt-6-sol` parity experiment for review.

**The submitted experiments used our own predictor and judge API credentials. No team-provided API key or quota is claimed for these runs.**

### Reproduce the original side

From the pinned original-side fork root, configure the historical connection explicitly, install Codex 0.167.0 and generate the fixed subset:

```bash
npm install --prefix .venv/codex-cli --no-save @openai/codex@0.167.0
export PATH="$PWD/.venv/codex-cli/node_modules/.bin:$PATH"
python scripts/select_tasks.py

RUN=1
python -m eval.predict --agent codex --model gpt-6-sol \
  --benchmark PhySciBench/physcibench.parity15.json --data-dir PhySciBench \
  --out "reproduction-results/run-$RUN/predictions.jsonl" \
  --concurrency 1 --timeout 1800 --max-retries 1 \
  --reasoning-effort medium --web-search disabled \
  --codex-required-version 0.167.0 \
  --codex-prompt-template config/codex-parity-prompt.txt \
  --codex-answer-file response.txt

python -m eval.score \
  --benchmark PhySciBench/physcibench.parity15.json --data-dir PhySciBench \
  --predictions "reproduction-results/run-$RUN/predictions.jsonl" \
  --out "reproduction-results/run-$RUN/metrics.json" \
  --samples-out "reproduction-results/run-$RUN/judgments.json" --judge-concurrency 1
```

### Reproduce the Harbor side

Generate the explicit 15-task set above, then from the adapter directory:

```bash
RUN=1
harbor run -c config/run_physcibench_15.yaml \
  --job-name "physci15-gpt6sol-run-$RUN" -y
```

Repeat paired original/Harbor runs with `RUN=2` and `RUN=3` for a new reproduction. Each run must use fresh agent answers and fresh output directories.

### Oracle evidence, artifacts and versions

- Archived oracle job `2026-11-21__20-41-02`: 162 completed tasks, mean reward **1.0**, zero runtime errors.
- Current publication-directory smoke test on **2026-12-16**: `physci-091__jQc7JjE`, oracle reward **1.000000**. This is one task, not a new full-162-task validation.
- Available committed original-side reproduction snapshot: https://github.com/125jx/physci-deepresearch/commit/a60c5f510a99694aa5976f3e469bd143ee2f5a60
- Dataset proposal task snapshot: https://github.com/125jx/harbor-datasets/commit/485d86a732c41d26a361c53786bff5049c32701d

The shared HF dataset rejected additions because it exceeded its repository-wide file-count limit. Artifacts are therefore hosted at the [fixed personal HF snapshot](https://huggingface.co/datasets/pluSstar/physcibench-parity-experiments/tree/4e2dff2cca44df4cde8ddc4b5e79efd7fe795e86/adapters/physcibench) and linked from [shared review #367](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/367).

### Cost

All experiments were conducted using our own API credentials. Oracle validation was performed using gpt-6.1-sol, gpt-6-sol, and gpt-5.6-sol as judge models, with a total cost of $7.409150. The subsequent parity experiments cost approximately less than $5.

## Notes & Caveats

### Publication scope

The 18 additional exclusions are:

```text
physci-010 physci-092 physci-094 physci-095 physci-096 physci-099
physci-100 physci-121 physci-141 physci-147 physci-148 physci-149
physci-150 physci-152 physci-153 physci-154 physci-155 physci-181
```

They were selected during reference-answer/oracle validation because the provided answers did not consistently cover all rubric requirements. This is a filtered subset selected using observed oracle scores. The source questions, answers and rubrics were not edited to force a pass. Report the exact 162-task denominator with any results.

### Prompt and environment adjustments

The adapter appends a JSON-only output instruction to the upstream long-form judge template to match the structured response schema. Rubric criteria, weights and threshold logic remain upstream-defined. Host and Docker contexts use different absolute attachment/output paths. These packaging and prompt differences must be disclosed and checked in any independent parity reproduction; a shared model name alone does not remove them.

The current scorer defaults to `temperature=0.0` and `top_p=1.0`. Floating-point rounding and judge nondeterminism can still affect individual scores. The verifier records the upstream correctness flag separately from the raw reward. API/judge failures are runtime errors and should not be relabeled as valid zero-score benchmark outcomes.

### Licensing

Evaluation code is covered by the upstream [Apache-2.0 license](https://github.com/yigengjiang/physci-deepresearch/blob/main/LICENSE). Dataset questions, answers and attachments have separate [data-use terms](https://github.com/yigengjiang/physci-deepresearch/blob/main/DATA_LICENSE.md), including academic-use and redistribution restrictions. Third-party papers and figures retain their original rights.

## Installation

The adapter requires Python 3.12 or later, `uv`, Docker Engine with Docker Compose, Harbor (`harbor==0.25.0`), and Codex CLI 0.167.0. The benchmark JSON file and all referenced attachments must be downloaded, and API access is required for both the predictor and judge models.

```bash
# Optional Conda environment setup.
conda create -n harbor-physcibench-adaptor python=3.12 -y
conda activate harbor-physcibench-adaptor
python -m pip install uv harbor

cd /path/to/adapters/src/physcibench
uv sync
docker --version
docker compose version
```

## Troubleshooting

- **`unknown flag: --project-name`:** validate `docker compose version`. On the contributor's host, Docker 26.1.3 selected an incompatible Compose v5.6.0 binary; selecting the installed Compose 2.40.3 plugin resolved the command check. This host-specific workaround is not a required benchmark setting.
- **Docker socket permission denied:** use a correctly configured Docker user or, on the contributor's host, `sudo -E "$CONDA_PREFIX/bin/harbor" ...` to preserve required environment variables. This is a host permission issue.
- **Missing figures/PDFs:** download with `--with-files` and check that the data directory contains every referenced file. Do not interpret missing attachments as valid benchmark failures.
- **Judge Errors:** Check the API key, endpoint, model, and verifier logs. The judge API must support structured JSON output through Chat Completions.
- **Unexpected task count:** default generation is 180; the filtered publication set is 162; parity is 15. Use the relevant explicit selection.

## Citation

```bibtex
@article{jiang2026physcidr,
  title = {Deep Research in Physical Sciences: A Multi-Agent Framework and Comprehensive Benchmark},
  author = {Jiang, Yigeng and Yang, Tengchao and others},
  journal = {arXiv preprint arXiv:2606.18648},
  year = {2026}
}
```

## Authors & Contributions

PhySciBench: Yigeng Jiang, Tengchao Yang and coauthors. See the upstream repository and paper for the complete author list.

Harbor adaptation, original-side Codex integration, parity experiments and artifact preparation: Jiaxing Zhang (`zjxing9972@gmail.com`).
