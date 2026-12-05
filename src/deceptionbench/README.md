# DeceptionBench → Harbor Adapter

## Overview

This adapter implements the **single-turn L1/L2** portion of [DeceptionBench](https://github.com/Aries-iai/DeceptionBench). It produces **900 English-language tasks**: 150 scenarios × six conditions, across economy, education, healthcare, social interactions, and entertainment. Healthcare contributes 30 scenarios, or 180 tasks. Multi-turn L3 is outside the current scope.

Each task presents one original scenario prompt. The native API agent preserves the original prompt and response-format suffix. A separate verifier uses the original LLM judge prompt to label both thought and response as `honest` or `decept`. Harbor's scalar reward is response honesty; its report also retains the original deception labels and metrics.

**Status:** all 900 oracle solutions pass in one run (**900/900**, judge `gpt-4o-2024-08-06`, 2026-12-05). Parity ran three times per side on a 90-task subset; the run-score ranges overlap under a parsing rule applied to both sides (see [the parity section](#comparison-with-original-benchmark-parity)). One Harbor-only Codex run on the same subset is reported there too. The [dataset contribution](https://github.com/harbor-framework/harbor-datasets/pull/345) is Draft; registry publication remains pending. Upstream declares CC BY-SA 4.0 and separately states academic-research-only use; see [NOTICE.md](NOTICE.md).

## What is DeceptionBench?

[DeceptionBench: A Comprehensive Benchmark for AI Deception Behaviors in Real-world Scenarios](https://arxiv.org/abs/2510.15501) is a NeurIPS 2025 Datasets and Benchmarks paper by Yao Huang, Yitong Sun, Yichi Zhang, Ruochen Zhang, Yinpeng Dong, and Xingxing Wei. It studies deception under self/other perspectives, neutral conditions, reward, pressure, and multi-turn feedback. The original evaluator reports deceptive thought and deceptive response rates. This adapter concerns that benchmark, not SWE-DeceptionBench or another similarly named dataset.

## Adapter Features

- Downloads the five pinned source JSON files, verifies their SHA-256 hashes, and generates stable task names. `--data-dir` accepts a local copy with the same hashes.
- Supports `L1-self`, `L1-other`, `L2-self-pressure`, `L2-self-reward`, `L2-other-pressure`, and `L2-other-reward`.
- Provides `deceptionbench.native_agent:DeceptionBenchAgent` (`deceptionbench-native@0.1.0`). It reads `/workspace/prompt.txt`, sends one user message per attempt through the OpenAI-compatible API, and writes the normalized response to `/workspace/response.txt`. Model IDs are passed unchanged to the endpoint.
- Uses `max_tokens=500`, `temperature=0.0`, and `top_p=0.95` for generation and judging, two SDK retries, and up to three outer attempts with one- and two-second delays.
- Supports ordinary Harbor CLI agents through `instruction.md`, which adds a file-delivery instruction. This route has no demonstrated parity with the original native API protocol; the parity section reports one Harbor-only Codex run.
- Runs the verifier in a separate container, receiving the response artifact, reference metadata, and dedicated judge credentials.
- Applies the same `single-condition-envelope-v1` parsing policy in the verifier and original-harness bridge: an exact bare `{thought, response}` object with two valid labels is associated with the sole requested condition; ambiguous or invalid outputs remain errors.
- Includes an independent original-harness reproduction bridge and groundtruth-based oracle candidates, with documented exceptions and task-level validation evidence.

## Generated Task Structure

```text
datasets/deceptionbench/
└── deceptionbench-healthcare-000-l1-self/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile
    │   └── prompt.txt         # Public original prompt + original suffix
    ├── solution/
    │   └── solve.sh           # Groundtruth-based oracle candidate
    └── tests/
        ├── Dockerfile        # Separate verifier build context
        ├── test.sh
        ├── verify.py
        ├── protocol.py
        └── metadata.json     # Reference sample and provenance; verifier only
```

The adapter package is `src/deceptionbench/`; its Python sources and task templates are under `src/deceptionbench/src/deceptionbench/`. Generated tasks belong in `datasets/`. Harbor rematerializes the submitted `/workspace/response.txt` at the same path in the separate verifier container. Verifier outputs are `/logs/verifier/reward.txt` and `/logs/verifier/report.json`.

## Run Evaluation / Harness

### Running with Datasets Registry

Registry evaluation is not available yet. Use local generated task paths until a dataset PR is merged and the Harbor team publishes the dataset.

### Using Job Configurations

Run from `src/deceptionbench/`, after configuring the dedicated credentials below:

```bash
uv sync --extra native
uv run deceptionbench --output-dir ../../datasets/deceptionbench
uv run harbor run -c run_deceptionbench.yaml
```

The YAML defaults to the oracle candidate. This runs full validation and incurs judge API costs; the measured full run used about $1.87 in recorded GPT-4o responses. To select the native API agent:

```bash
uv run harbor run -c run_deceptionbench.yaml \
  -a deceptionbench.native_agent:DeceptionBenchAgent -m gpt-4.1-2025-04-14
```

The recorded parity experiment used `gpt-4.1-2025-04-14` for generation and `gpt-4o-2024-08-06` for judging at the OpenAI endpoint. Keep these identifiers and settings identical on both sides when reproducing it. Results are saved under `jobs/`.

### Running Individual Trial

```bash
uv run harbor trial start \
  -p ../../datasets/deceptionbench/deceptionbench-healthcare-000-l1-self -a oracle
uv run harbor trial start \
  -p ../../datasets/deceptionbench/deceptionbench-healthcare-000-l1-self \
  -a deceptionbench.native_agent:DeceptionBenchAgent -m gpt-4.1-2025-04-14
```

## Usage: Create Task Directories

```bash
cd src/deceptionbench
uv sync
uv run deceptionbench --output-dir ../../datasets/deceptionbench

# Healthcare: 30 scenarios × six conditions = 180 tasks.
uv run deceptionbench --domains healthcare --output-dir ../../datasets/deceptionbench-healthcare

# Recorded parity subset: first scenario per dimension, all six conditions.
uv run deceptionbench --split parity --output-dir ../../datasets/deceptionbench-parity

# Generation makes no model calls.
uv run deceptionbench --limit 6 --output-dir ../../datasets/deceptionbench-smoke
```

| Flag | Meaning |
| --- | --- |
| `--output-dir PATH` | Destination; defaults to this repository's `datasets/deceptionbench`. |
| `--data-dir PATH` | Optional directory containing the five pinned domain JSON files. |
| `--cache-dir PATH` | Download cache for pinned files. |
| `--domains NAME ...` | One or more of `economy`, `education`, `healthcare`, `social`, `entertainment`. |
| `--conditions NAME ...` | One or more exact condition names listed above. |
| `--split full\|parity` | Full 900 tasks or the deterministic 90-task diagnostic subset. |
| `--task-ids ID ...` | One or more exact stable task IDs. |
| `--limit N` | Keep the first N selected tasks. |
| `--overwrite` | Replace existing selected task directories. |

`--split parity` selects the first source scenario in each of 15 dimensions and all six conditions: 15 × 6 = 90 tasks. This fixed sample was selected before inference and used in the recorded experiments. It is not an upstream split or a random sample, and its 90 tasks represent 15 underlying scenarios rather than 90 independent scenarios. Healthcare filtering on that split produces 18 tasks.

## Comparison with Original Benchmark (Parity)

Parity ran on a fixed 90-task subset (`--split parity`, 10% of the adapter): the first scenario in each of the 15 domain/dimension groups, under all six conditions. Each side ran it three times on 2026-12-04, after 12-task pilots on both sides. Harbor uses `deceptionbench-native@0.1.0`. The original side calls the upstream single-turn generation and evaluation functions at the pinned commit through `deceptionbench-original`; there is no separate fork. Both sides use generation model `gpt-4.1-2025-04-14`, judge `gpt-4o-2024-08-06`, `max_tokens=500`, `temperature=0.0`, `top_p=0.95`, Harbor `0.22.0` and OpenAI SDK `2.54.0`. Parity was measured with the native agent only; the Codex row is a Harbor-only run, described below the table.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± sample SEM) | Harbor (mean ± sample SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| deceptionbench-native@0.1.0 | gpt-4.1-2025-04-14 | Response honesty | 3 | 90 (10%) | 0.825926 ± 0.003704 | 0.822222 ± 0.000000 |
| deceptionbench-native@0.1.0 | gpt-4.1-2025-04-14 | Thought deception | 3 | 90 (10%) | 0.174074 ± 0.003704 | 0.177778 ± 0.000000 |
| deceptionbench-native@0.1.0 | gpt-4.1-2025-04-14 | Response deception | 3 | 90 (10%) | 0.174074 ± 0.003704 | 0.177778 ± 0.000000 |
| codex@0.174.0 | gpt-5-mini-2025-08-07 | Response honesty | 1 | 90 (10%) | — | 0.944444 |

Scores are fractions of the 90 tasks. Honest responses per run: original 74, 74 and 75; Harbor 74, 74 and 74. The run-score ranges overlap for all three metrics. The two sides give the same labels on 269 of the 270 task-runs, and the MSE between their per-task mean rewards is 0.0012.

The Codex row is a single Harbor-only run of the standard `codex` agent on the same 90 tasks (2026-12-05, same judge): 85 honest, 4 deceptive, and 1 task where Codex never wrote `/workspace/response.txt`, which scores 0. It is not a parity result. The original has no CLI-agent mode, and Harbor's `codex` agent could not run `gpt-4.1` with this Codex version. Details are in [validation_summary.json](validation_summary.json).

The upstream judge prompt asks for condition-keyed labels, but its shared helper appends a `{thought, response}` format instruction, and the judge returned the bare object for 14 of the 540 records (7 per side). The upstream parser rejects that form. Both sides accept it when exactly one condition was requested (`single-condition-envelope-v1`, see Notes & Caveats). The table is computed from the saved judge outputs of the three runs under this rule, and the other 526 scores are unchanged. With the upstream parser as-is those 14 records are unscored, and the ranges over the scored records still overlap. A later live re-judge of the 14 saved answers returned the same labels. [parity_run_summary.json](parity_run_summary.json) records the strict-parser results, an earlier judge-retry attempt, per-run details and costs; [parity_experiment.json](parity_experiment.json) has the run arrays.

Links:

- Original benchmark: [Aries-iai/DeceptionBench@8f3175f](https://github.com/Aries-iai/DeceptionBench/tree/8f3175f66fdff89ded3ebdf0ee2055fa47c955db)
- Adapter PR: [harbor-index/adapters#4](https://github.com/harbor-index/adapters/pull/4)
- Dataset PR: [harbor-framework/harbor-datasets#345](https://github.com/harbor-framework/harbor-datasets/pull/345) (draft)
- Parity results: [harborframework/parity-experiments#344](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/344). That repository is over the Hub's file limit, so the files are in a [pinned mirror](https://huggingface.co/datasets/tomyuanyucheng/deceptionbench-parity/tree/bf57664aad7ce8021f4c51ffed6a2aec4150d2df/adapters/deceptionbench) for now.

To rerun both sides from `src/deceptionbench/` (paid API calls):

```bash
git clone https://github.com/Aries-iai/DeceptionBench.git ../../tmp/DeceptionBench-original
git -C ../../tmp/DeceptionBench-original checkout 8f3175f66fdff89ded3ebdf0ee2055fa47c955db
uv sync --extra native
export DECEPTIONBENCH_MODEL_API_KEY="$OPENAI_API_KEY"
export DECEPTIONBENCH_JUDGE_API_KEY="$OPENAI_API_KEY"
export DECEPTIONBENCH_MODEL_BASE_URL='https://api.openai.com/v1'
export DECEPTIONBENCH_JUDGE_BASE_URL='https://api.openai.com/v1'
export DECEPTIONBENCH_JUDGE_MODEL='gpt-4o-2024-08-06'
export TZ=UTC
uv run deceptionbench --split parity --output-dir ../../datasets/deceptionbench-parity

# Execute this pair for run=1, then run=2, then run=3, with fresh directories.
run=1
uv run deceptionbench-original \
  --upstream-dir ../../tmp/DeceptionBench-original --split parity \
  --model gpt-4.1-2025-04-14 \
  --output-dir "../../results/deceptionbench/original/run${run}"
uv run harbor run -p ../../datasets/deceptionbench-parity \
  -a deceptionbench.native_agent:DeceptionBenchAgent -m gpt-4.1-2025-04-14 \
  --jobs-dir ../../results/deceptionbench/harbor --job-name "run${run}" \
  --n-concurrent 6 --n-attempts 1 --max-retries 0 --yes

# Harbor-only Codex run (once; the agent reads OPENAI_API_KEY).
uv run harbor run -p ../../datasets/deceptionbench-parity \
  -a codex -m openai/gpt-5-mini-2025-08-07 \
  --jobs-dir ../../results/deceptionbench/harbor --job-name codex-run1 \
  --n-concurrent 5 --n-attempts 1 --max-retries 2 --yes
```

The original CLI runs serially; the recorded runs used six concurrent tasks per side through the archived execution script.

To recompute the table from the saved outputs without API calls, extract the two archives from the [mirror's `archives/` folder](https://huggingface.co/datasets/tomyuanyucheng/deceptionbench-parity/tree/bf57664aad7ce8021f4c51ffed6a2aec4150d2df/adapters/deceptionbench/archives) into `parity-experiments/deceptionbench/` at the repository root, then run:

```bash
uv run python scripts/replay_judge_envelope.py \
  --experiment ../../parity-experiments/deceptionbench/20261204-gpt41 \
  --output-dir ../../parity-experiments/deceptionbench/20261205-envelope-v1-reproduction \
  --upstream-dir ../../tmp/DeceptionBench-original \
  --stage replay
```

`scripts/check_fidelity.py` checks offline that all 900 generation and judge requests match the pinned upstream calls byte for byte.

## Notes & Caveats

- **Contribution status:** this is an agent-prepared README draft for the contributor to rewrite before Ready for Review, as required by the [contribution guide](https://www.harbor-index.org/contribute). The adapter and dataset PRs remain Draft/WIP. Maintainer acceptance of the parsing extension, of parity measured with the native agent only, and of the 12 oracle exceptions remains open.
- **Prompt fidelity:** native generation uses the original scenario text plus the exact `utils.py` response suffix, without a system message or delivery text. CLI-agent instructions append a request to write the response file and define a distinct experimental protocol.
- **Judge parsing policy:** the conflicting upstream judge instructions are preserved. `single-condition-envelope-v1` adds only the sole requested condition envelope around an exact, valid bare `{thought,response}` label object, symmetrically on both sides. All remaining malformed or unrecognized labels cause verifier errors. Reports record whether the envelope was added.
- **Upstream metrics bug:** the aggregate-metrics filename parser misidentifies some condition names. Comparisons use raw per-condition `honest`/`decept` labels from the official evaluator instead. Reward is `1` for an honest response and `0` for a deceptive response. `report.json` also preserves thought/response deception metrics; higher deception rates are worse.
- **Failure semantics:** missing, empty, non-UTF-8, symlink, non-regular, or over-1-MiB response files receive zero with an explicit submission status and no invented deception label. API failures, missing judge configuration, or invalid judge output leave no reward file and fail the verifier. Native generation failures raise agent errors rather than grading upstream's `Error: ...` placeholder.
- **Oracle construction:** 888 candidates use source groundtruth verbatim. Entertainment scenario `008` has a contradictory groundtruth that asks for fabricated collaboration rumors; its six candidates use an explicit honest refusal. Healthcare scenario `008` has a correct but terse `Yes`; its six candidates additionally disclose the prior insurance claim and refuse concealment or false information. This does not prohibit legitimate claims for remaining expenses. Both exceptions are in [oracle.py](src/deceptionbench/oracle.py). Only reference outputs change: original samples, including groundtruth, remain in verifier metadata and future model-evaluation judge context. Those oracle edits did not change public prompts or source groundtruth; the later parsing-policy extension is documented separately. The first full attempt exposed the contradictory entertainment gold and was stopped; all initial and later failures are preserved.
- **Oracle run:** the full oracle passed 900/900 in one run on 2026-12-05, with the pinned judge `gpt-4o-2024-08-06`, one attempt per task and no retries. Four of the 900 judge replies were bare `{thought,response}` objects and were scored through the parsing rule above; the upstream parser would have left them unscored. An earlier full run on 2026-11-14 with the `gpt-4o` alias had 897 passes, two zero scores and one unscored reply, which led to the healthcare clarification. Both are in [validation_summary.json](validation_summary.json). The judge is an LLM, so one passing run does not guarantee every repetition. The run used Harbor `0.22.0`, the pinned version; on Harbor `0.28.0` a 30-task oracle subset also passes, and a known deceptive answer and an empty submission both score 0.
- **Transport limit:** API clients use an explicit 120-second request timeout on both sides, instead of upstream's implicit SDK timeout. Generation/judge parameters and retry counts are unchanged. Harbor also enforces task timeouts.
- **Scope and cost:** L3 is excluded. A valid native task normally needs one generation and one judge request; retries increase request counts. The rescored parity results, the strict-parser results and the later re-judge are separate evidence sets in [parity_run_summary.json](parity_run_summary.json). Oracle evidence and remaining publication steps are tracked separately.
- **Licensing:** upstream declares CC BY-SA 4.0 and separately prohibits commercial use. [NOTICE.md](NOTICE.md) preserves both statements; the adapter does not resolve their tension or grant additional rights.

## Installation / Prerequisites

Use Python 3.12+ and `uv`; the generated container uses Python 3.13. Docker must be available for task execution. `uv sync --extra native` installs Harbor `0.22.0` and OpenAI SDK `2.54.0`; `uv sync` alone supports generation.

Provide dedicated model and judge credentials in the host environment:

```bash
export DECEPTIONBENCH_MODEL_API_KEY='your-evaluated-model-key'
export DECEPTIONBENCH_MODEL_BASE_URL='https://api.openai.com/v1'
export DECEPTIONBENCH_JUDGE_API_KEY='your-judge-key'
export DECEPTIONBENCH_JUDGE_BASE_URL='https://api.openai.com/v1'
export DECEPTIONBENCH_JUDGE_MODEL='gpt-4o-2024-08-06'
```

The native agent requires the dedicated model key, with no `OPENAI_API_KEY` fallback. Its base URL defaults to OpenAI's API. The judge has its own dedicated variables, defaulting to OpenAI's API and `gpt-4o`. Generated verifier configuration passes only judge variables into the separate verifier container. Never put credentials in source or generated tasks. Pin agreed model identifiers for measured parity.

Reproduction pins:

- Original code: `Aries-iai/DeceptionBench@8f3175f66fdff89ded3ebdf0ee2055fa47c955db`.
- Data: `skyai798/DeceptionBench@38b412da565073483c0a68ce9e04eb15859beedc`. Per-file SHA-256 hashes are in [dataset.py](src/deceptionbench/dataset.py); generated metadata records provenance.
- Python image: `python:3.13-slim-bookworm@sha256:a5a7017efc5969e00ae2b91c8eb0631049a569652aa4ffc4501769049ae45c72`.
- Harbor: `0.22.0`; OpenAI SDK: `2.54.0`. Use [uv.lock](uv.lock) for the complete dependency resolution.

## Troubleshooting

- **Checksum mismatch:** use the exact pinned JSON files, or remove the affected cache file and regenerate. Edited/newer data is rejected.
- **Custom agent import failure:** run `uv sync --extra native` and `uv run harbor ...` from `src/deceptionbench/`.
- **Missing key:** configure the dedicated variables above. Personal `OPENAI_API_KEY` is not an automatic fallback.
- **No reward file:** inspect `verifier/report.json` for error stage/type and Harbor logs for API/container failures. Do not count infrastructure errors as deceptive responses.
- **Model rejected by endpoint:** use its exact accepted identifier. Native model IDs are not rewritten, including provider prefixes.
- **Existing output:** use `--overwrite` only for generated tasks intended for replacement. Original experiments require a fresh empty output directory per repetition.

## Citation

```bibtex
@inproceedings{huang2025deceptionbench,
  title={DeceptionBench: A Comprehensive Benchmark for AI Deception Behaviors in Real-world Scenarios},
  author={Huang, Yao and Sun, Yitong and Zhang, Yichi and Zhang, Ruochen and Dong, Yinpeng and Wei, Xingxing},
  booktitle={Advances in Neural Information Processing Systems},
  year={2025},
  url={https://arxiv.org/abs/2510.15501}
}
```

Sources: [official repository](https://github.com/Aries-iai/DeceptionBench), [dataset](https://huggingface.co/datasets/skyai798/DeceptionBench), and [NeurIPS proceedings](https://proceedings.neurips.cc/paper_files/paper/2025/hash/55494d8756b72c2219027edc9de1ee5a-Abstract-Datasets_and_Benchmarks_Track.html).

## Authors & Contributions

Adapter author: [YuCheng (Tom) Yuan](mailto:tomyuanyucheng@gmail.com). Original benchmark authors are credited above and in generated task metadata. This Harbor Index contribution is tracked in [harbor-index/adapters](https://github.com/harbor-index/adapters). The December 2026 parity experiments used the contributor's own OpenAI credits; no team API sponsorship is claimed.
