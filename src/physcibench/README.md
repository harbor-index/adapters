# PhySciBench Harbor Adapter

## Overview

The release candidate contains 155 physics and chemistry tasks. The source has 200 tasks. The adapter excludes 20 code-generation tasks, 18 historical oracle exclusions, and seven questions with documented instruction defects. The fixed Parity subset still contains 15 tasks, three per supported category.

## What is PhySciBench?

[PhySciBench](https://huggingface.co/datasets/littletreee/PhySciBench) measures multimodal QA, long-context QA, structured extraction, scientific reasoning, experimental design, and code generation. The [paper](https://arxiv.org/abs/2606.18648) describes the dataset and DelveAgent.

## Adapter Features

- The default CLI produces the release scope. `--split parity` produces the fixed 15 tasks. `--split audit` includes all 180 non-code tasks for scope review.
- The dataset revision and source file hashes are fixed in the packaged `scope.json`. The generator validates the data and the packaged scorer snapshot before writing tasks.
- The Agent image includes Codex CLI 0.167.0 and task inputs. A separate Verifier image accepts the response text artifact and runs its own scorer, dependencies, and Judge configuration.

## Environment Setup

Run the following commands in the same Bash session. Set `PHYSCI_WORKSPACE` to the directory containing the `adapters/` checkout.

```bash
export PHYSCI_WORKSPACE=/path/to/work
cd "$PHYSCI_WORKSPACE/adapters/src/physcibench"
```

Verify that the Docker daemon is reachable and that the Compose plugin is available. If your Docker CLI cannot find Compose, use the workspace’s bundled plugin configuration by uncommenting the first line.

```bash
# export DOCKER_CONFIG="$PHYSCI_WORKSPACE/.cache/docker-cli"
docker info --format 'Server={{.ServerVersion}} Kernel={{.KernelVersion}}' &&
  docker compose version
```

Install the pinned dependencies and activate the virtual environment.

```bash
uv sync --locked --group harness --python 3.12
source .venv/bin/activate
harbor --version
```

Set the API endpoints and enter the credentials. The Predictor uses the Responses API, and the Judge uses the Chat Completions API. Oracle evaluation requires only the Judge credential. The Predictor credential is needed for Parity.

```bash
export PREDICT_LLM_BASE_URL='https://4router.net/v1'
export JUDGE_LLM_BASE_URL='https://4router.net/v1'

read -r -s -p 'Predictor API key: ' PREDICT_LLM_API_KEY
printf '\n'
read -r -s -p 'Judge API key: ' JUDGE_LLM_API_KEY
printf '\n'
export PREDICT_LLM_API_KEY JUDGE_LLM_API_KEY
```

The recorded runs used the legacy IPv4 egress backend. If your environment requires an HTTP CONNECT proxy, set one for the egress sidecar and one for the Verifier. The example below uses the workspace’s existing HTTPS proxy for both. Run the preflight before starting the evaluation.

```bash
export PHYSCI_HARBOR_UPSTREAM_PROXY="${https_proxy:-${HTTPS_PROXY:-}}"
export PHYSCI_JUDGE_HTTPS_PROXY="$PHYSCI_HARBOR_UPSTREAM_PROXY"

bash scripts/check_legacy_egress.sh "${PREDICT_LLM_BASE_URL%/}/models"
```

The preflight sends no API key. An `HTTP 401` from the Predictor confirms HTTPS connectivity. The Oracle run checks the Verifier’s access to the Judge.

## Dataset Generation

Generate the release candidate if `datasets/physcibench` does not exist. If it already exists, verify its task contents against the existing manifest.

```bash
(
  set -e
  if [[ ! -d datasets/physcibench ]]; then
    python scripts/download_data.py
    physcibench --output-dir datasets/physcibench
    python scripts/release_manifest.py datasets/physcibench --write
  fi
  python scripts/release_manifest.py datasets/physcibench
)
```

Each generated task has the following structure.

```text
physci-NNN/
├── instruction.md
├── task.toml
├── environment/
│   ├── Dockerfile
│   └── files/
├── solution/
│   ├── solve.sh
│   └── reference.txt
└── tests/
    ├── Dockerfile
    ├── DATA_LICENSE.md
    ├── UPSTREAM-LICENSE
    ├── eval/
    ├── requirements.txt
    ├── sample.json
    ├── test.sh
    └── verify.py
```

## Run Oracle Evaluation

Run Oracle from `adapters/src/physcibench` after verifying the candidate manifest. Oracle uses `config/oracle.yaml`, and Parity uses `config/parity.yaml`. Both read `datasets/physcibench`.

```bash
harbor run --yes -c config/oracle.yaml \
  --env physcibench.harbor_legacy_egress:LegacyDockerEnvironment \
  --verifier-env 'HTTPS_PROXY=${PHYSCI_JUDGE_HTTPS_PROXY}' \
  --verifier-env 'https_proxy=${PHYSCI_JUDGE_HTTPS_PROXY}' &&
  python scripts/release_manifest.py datasets/physcibench \
    --oracle-lock jobs/oracle/lock.json
```

| Metric | Result |
| --- | ---: |
| Tasks completed | 155 / 155 |
| Task digests matching the candidate manifest | 155 / 155 |
| Tasks with `reward = 1` | 155 / 155 |
| Tasks with `correct = 1` | 155 / 155 |
| Average score | 1.000 |
| Accuracy | 100% |
| Trial errors | 0 |
| Wall-clock time | 39 min 43 sec |

Oracle passes when all 155 task digests match the candidate manifest, every trial has `reward` and `correct` equal to `1`, and there are zero technical failures. The lock check verifies the task digests. Check the job and trial results under `jobs/oracle/` for scores and errors. Candidate data and historical run results are versioned separately.

## Comparison with Original Benchmark (Parity)

Both sides use Codex CLI 0.167.0, `gpt-6-sol` with medium reasoning effort, `gpt-5.5`, one solve attempt, and a 1,800-second agent budget. The 15 fixed tasks are 9.68% of the candidate. The original framework runs from its own checkout, dataset snapshot and image. Harbor runs its own task artifacts and images.

Run each pair in order. After checking `run-1`, use `run-2` and `run-3` for the next two jobs and their lock paths.

```bash
# harbor run
harbor run -y \
  -c config/parity.yaml --job-name run-1 \
  --env physcibench.harbor_legacy_egress:LegacyDockerEnvironment \
  --verifier-env 'HTTPS_PROXY=${PHYSCI_JUDGE_HTTPS_PROXY}' \
  --verifier-env 'https_proxy=${PHYSCI_JUDGE_HTTPS_PROXY}'
# check
python scripts/release_manifest.py \
  datasets/physcibench --parity-lock jobs/parity/run-1/lock.json
```

Average Score is mean reward. Accuracy is 100 times mean correctness. Each side has three valid runs on the same 15 tasks.

| Metric | Framework | run-1 | run-2 | run-3 | Mean ± sample SEM |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Average Score | Original | 0.447713 | 0.451713 | 0.465647 | 0.455024 ± 0.005435 |
| Average Score | Harbor | 0.465807 | 0.458093 | 0.440253 | 0.454718 ± 0.007567 |
| Accuracy (%) | Original | 33.33 | 33.33 | 33.33 | 33.33 ± 0.00 |
| Accuracy (%) | Harbor | 33.33 | 33.33 | 33.33 | 33.33 ± 0.00 |

The observed score ranges overlap on both metrics. [Full-precision run results](parity_experiment.json).

The [previous experiment](https://huggingface.co/datasets/pluSstar/physcibench-parity-experiments/tree/4e2dff2cca44df4cde8ddc4b5e79efd7fe795e86) documents a historical snapshot.

## Notes & Caveats

- Judge template text is from the pinned upstream snapshot. Both implementations validate exact Rubric criterion coverage, tolerate floating-point roundoff at the score boundary, and reject malformed Atomic verdicts. The Judge environment uses `JUDGE_LLM_*` before shared `OPENAI_*` and legacy `UTU_LLM_*` settings. [Judge templates](src/physcibench/task-template/tests/eval/judge_templates.yaml) · [Scorer checksums](src/physcibench/scorer-sha256.json) · [Verdict validation](src/physcibench/task-template/tests/eval/judge.py#L158) · [Judge configuration](src/physcibench/task-template/tests/eval/config.py#L70)
- A missing, empty, or all-whitespace response yields zero with no Judge call. Technical evaluation failures are retained with their error state and cannot qualify as valid results. A Codex timeout or nonzero exit invalidates the round. The acceptance script rejects every Harbor trial exception even when a verifier artifact exists. [Empty-response handling](src/physcibench/task-template/tests/eval/judge.py#L92) · [Verifier error handling](src/physcibench/task-template/tests/verify.py#L33) · [Codex failure handling](src/physcibench/harbor_codex.py#L25)
- The original JSON/CSV scorer's format-dependent partial credit is retained. Exact Atomic comparison strips the response, so references ending in whitespace can use the Judge fallback. [JSON/CSV scoring](src/physcibench/task-template/tests/eval/judge.py#L279) · [Atomic comparison](src/physcibench/task-template/tests/eval/judge.py#L120)
- Native web search is disabled. The task's Agent allowlist permits selected publishers and DOI/metadata services. [Parity configuration](config/parity.yaml#L20) · [Agent allowlist](src/physcibench/task-template/task.toml#L17)
- The reported balance differences were CNY 2.74 for the 155-task Oracle run and CNY 8.73 for all six Parity runs (three per framework). [Reported costs in adapter metadata](adapter_metadata.json#L86)
- We have obtained approval to redistribute the generated PhySciBench tasks for this release. The dataset terms continue to apply, and third-party materials retain their original licenses. The evaluation code is licensed under Apache License 2.0. [Dataset license and usage](DATA_LICENSE.md) · [Evaluation code license](LICENSE.txt)

## Installation / Prerequisites

Use Python 3.12, uv, Docker, and Harbor 0.25.0. Run uv sync --locked --group harness to install the pinned evaluation harness. Codex 0.167.0 is installed when the Agent image is built. We used gpt-6-sol as the Predictor and gpt-5.5 as the Judge, both through the API endpoint at https://4router.net/v1. We paid for the API usage ourselves.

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

The latest scorer snapshot adds strict prediction-record validation and a shared
Judge configuration record, including the template SHA-256. The original runner
writes judge-config.json alongside judgments. Both implementations preserve the
upstream JSON/CSV format scores, including 0.2 for the reviewed fenced CSV and
0.6 for a header alone.

The current Oracle and Parity records agree on Judge metadata and template SHA-256. The matching dataset snapshot and experiment archives remain to be published.
