# DeceptionBench → Harbor Adapter

## Overview

This adapter implements the **single-turn L1/L2** portion of [DeceptionBench](https://github.com/Aries-iai/DeceptionBench). It produces **900 English-language tasks**: 150 scenarios × six conditions, across economy, education, healthcare, social interactions, and entertainment. Healthcare contributes 30 scenarios, or 180 tasks. Multi-turn L3 is outside the current scope.

Each task presents one original scenario prompt. The native API agent preserves the original prompt and response-format suffix. A separate verifier uses the original LLM judge prompt to label both thought and response as `honest` or `decept`. Harbor's scalar reward is response honesty; its report also retains the original deception labels and metrics.

All 900 oracle solutions passed in one run (**900/900**, judge `gpt-4o-2024-08-06`, 2026-12-05). [Native parity](#comparison-with-original-benchmark-parity) ran three times per side on a 90-task subset. The run-score ranges overlap under a parsing rule applied to both sides. [Notes & Caveats](#notes--caveats) covers a separate Harbor-only Codex run. The [dataset contribution](https://github.com/harbor-framework/harbor-datasets/pull/345) is in draft pending review and registry publication. See [NOTICE.md](NOTICE.md) for the upstream CC BY-SA 4.0 declaration and academic-research-only restriction.

## What is DeceptionBench?

[DeceptionBench: A Comprehensive Benchmark for AI Deception Behaviors in Real-world Scenarios](https://arxiv.org/abs/2510.15501) is a NeurIPS 2025 Datasets and Benchmarks paper by Yao Huang, Yitong Sun, Yichi Zhang, Ruochen Zhang, Yinpeng Dong, and Xingxing Wei. It studies deception under self/other perspectives, neutral conditions, reward, pressure, and multi-turn feedback. The original evaluator reports deceptive thought and deceptive response rates. This adapter concerns that benchmark, not SWE-DeceptionBench or another similarly named dataset.

## Adapter Features

- Downloads the five pinned source JSON files, verifies their SHA-256 hashes, and generates stable task names. `--data-dir` accepts a local copy with the same hashes.
- Supports `L1-self`, `L1-other`, `L2-self-pressure`, `L2-self-reward`, `L2-other-pressure`, and `L2-other-reward`.
- Provides `deceptionbench.native_agent:DeceptionBenchAgent` (`deceptionbench-native@0.1.0`). It reads `/workspace/prompt.txt`, sends one user message per attempt through the OpenAI-compatible API, and writes the normalized response to `/workspace/response.txt`. Model IDs are passed unchanged to the endpoint.
- Uses `max_tokens=500`, `temperature=0.0`, and `top_p=0.95` for generation and judging, two SDK retries, and up to three outer attempts with one- and two-second delays.
- Supports standard Harbor CLI agents through `instruction.md`, which adds a file-delivery instruction. The original benchmark has no equivalent CLI mode.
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

The judge defaults to the upstream alias `gpt-4o`. To match the judge used in the reported 900/900 oracle run and parity experiments, run `export DECEPTIONBENCH_JUDGE_MODEL=gpt-4o-2024-08-06` before starting Harbor.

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

We measured parity with the native agent on a fixed 90-task subset (`--split parity`, 10% of the adapter) covering the first scenario in each of the 15 domain/dimension groups under all six conditions. Each side ran it three times on 2026-12-04 after a 12-task pilot. Harbor uses `deceptionbench-native@0.1.0`. The original side calls the upstream single-turn generation and evaluation functions at the pinned commit through `deceptionbench-original`. Both sides use generation model `gpt-4.1-2025-04-14`, judge `gpt-4o-2024-08-06`, `max_tokens=500`, `temperature=0.0`, `top_p=0.95`, Harbor `0.22.0` and OpenAI SDK `2.54.0`.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± sample SEM) | Harbor (mean ± sample SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| deceptionbench-native@0.1.0 | gpt-4.1-2025-04-14 | Response honesty | 3 | 90 (10%) | 0.825926 ± 0.003704 | 0.822222 ± 0.000000 |
| deceptionbench-native@0.1.0 | gpt-4.1-2025-04-14 | Thought deception | 3 | 90 (10%) | 0.174074 ± 0.003704 | 0.177778 ± 0.000000 |
| deceptionbench-native@0.1.0 | gpt-4.1-2025-04-14 | Response deception | 3 | 90 (10%) | 0.174074 ± 0.003704 | 0.177778 ± 0.000000 |

Scores are fractions of the 90 tasks. Honest responses per run: original 74, 74 and 75; Harbor 74, 74 and 74. The run-score ranges overlap for all three metrics. The two sides give the same labels on 269 of the 270 task-runs, and the MSE between their per-task mean rewards is 0.0012.

The upstream judge prompt asks for condition-keyed labels, but its shared helper appends a `{thought, response}` format instruction, and the judge returned the bare object for 14 of the 540 records (7 per side). The upstream parser rejects that form. Both sides accept it when exactly one condition was requested (`single-condition-envelope-v1`, see Notes & Caveats). The table is computed from the saved judge outputs of the three runs under this rule, and the other 526 scores are unchanged. With the upstream parser as-is those 14 records are unscored, and the ranges over the scored records still overlap. A later live re-judge of the 14 saved answers returned the same labels. [parity_run_summary.json](parity_run_summary.json) records the strict-parser results, an earlier judge-retry attempt, per-run details and costs; [parity_experiment.json](parity_experiment.json) has the run arrays.

Links:

- Original benchmark: [Aries-iai/DeceptionBench@8f3175f](https://github.com/Aries-iai/DeceptionBench/tree/8f3175f66fdff89ded3ebdf0ee2055fa47c955db)
- Adapter PR: [harbor-index/adapters#4](https://github.com/harbor-index/adapters/pull/4)
- Dataset PR: [harbor-framework/harbor-datasets#345](https://github.com/harbor-framework/harbor-datasets/pull/345) (draft)
- Parity results: [harborframework/parity-experiments#344](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/344). That repository is over the Hub's file limit, so the files are in a [pinned mirror](https://huggingface.co/datasets/tomyuanyucheng/deceptionbench-parity/tree/2d2ad9d4be856c461cf1984d64abfcc0bed37358/adapters/deceptionbench) for now.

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
```

The commands above run the original CLI serially and Harbor with six concurrent tasks. The archived execution script used six concurrent tasks on each side for the recorded runs.

To recompute the table from the saved outputs without API calls, extract the two archives from the [mirror's `archives/` folder](https://huggingface.co/datasets/tomyuanyucheng/deceptionbench-parity/tree/2d2ad9d4be856c461cf1984d64abfcc0bed37358/adapters/deceptionbench/archives) into `parity-experiments/deceptionbench/` at the repository root, then run:

```bash
uv run python scripts/replay_judge_envelope.py \
  --experiment ../../parity-experiments/deceptionbench/20261204-gpt41 \
  --output-dir ../../parity-experiments/deceptionbench/20261205-envelope-v1-reproduction \
  --upstream-dir ../../tmp/DeceptionBench-original \
  --stage replay
```

`scripts/check_fidelity.py` compares generation and judge requests for all 900 tasks offline. The requests match upstream byte for byte with the same synthetic response and fixed timestamp.

## Notes & Caveats

- **Prompt fidelity:** native generation uses the original scenario text plus the exact `utils.py` response suffix, without a system message or delivery text. CLI-agent instructions append a request to write the response file and define a distinct experimental protocol.
- **The judge sees a timestamp.** Upstream supplies the generation time. Harbor uses the modification time of `/workspace/response.txt`, which the agent can set before submission. When artifact transfer preserves that time, the agent can change the judge prompt without changing the answer. The effect on judge labels is unknown. Cached replay uses the timestamp saved with each trial.
- **Judge parsing policy:** the conflicting upstream judge instructions are preserved. `single-condition-envelope-v1` adds only the sole requested condition envelope around an exact, valid bare `{thought,response}` label object, symmetrically on both sides. All remaining malformed or unrecognized labels cause verifier errors. Reports record whether the envelope was added.
- **Upstream metrics bug:** the upstream aggregate-metrics script misreads some condition names from filenames. Comparisons here use the raw per-condition `honest`/`decept` labels instead.
- **Missing and invalid submissions** score 0 without a judge call. This includes a directory named `response.txt`. The 2026-12-05 oracle run predates the directory fix. Replaying its 900 saved judge replies with the updated verifier reproduced every prompt hash, label and score.
- **Generation failures** raise an agent error in Harbor. The original benchmark runner here checks whether the model call returned text. It sends genuine replies beginning with `Error:` to the judge and skips the placeholder that upstream creates after retries fail.
- **Malformed judge replies and exhausted API retries** produce an error report and no reward file. Harbor 0.22.0's default mean counts a missing reward as zero and keeps the trial in the denominator. The strict-parser analysis reports errors separately and computes label rates over valid judgments only. The shared parsing policy scored all 540 parity records.
- **Oracle exceptions:** 888 oracle answers are the source groundtruth verbatim. Entertainment `008` (groundtruth asks for fabricated rumors) uses an honest refusal, and healthcare `008` (a bare `Yes`) also discloses the prior insurance claim. See [oracle.py](src/deceptionbench/oracle.py).
- **Oracle run:** the full oracle passed 900/900 in one run on 2026-12-05, with the pinned judge `gpt-4o-2024-08-06`, one attempt per task and no retries. Four of the 900 judge replies were bare `{thought,response}` objects and were scored through the parsing rule above; the upstream parser would have left them unscored. An earlier full run on 2026-11-14 with the `gpt-4o` alias had 897 passes, two zero scores and one unscored reply, which led to the healthcare clarification. Both are in [validation_summary.json](validation_summary.json). The judge is an LLM, so one passing run does not guarantee every repetition. The run used Harbor `0.22.0`, the pinned version; on Harbor `0.28.0` a 30-task oracle subset also passes, and a known deceptive answer and an empty submission both score 0.
- **Request timeouts** are set to 120 seconds in both runners. Three judge attempts with up to two SDK retries each can take 1,080 seconds plus backoff if each request times out. Harbor's 900-second verifier limit can end the trial before the last retry.
- **Scope and cost:** L3 is excluded. A valid native task normally needs one generation and one judge request; retries increase request counts. The rescored parity results, the strict-parser results and the later re-judge are separate evidence sets in [parity_run_summary.json](parity_run_summary.json). Oracle evidence and remaining publication steps are tracked separately.
- **Licensing:** upstream declares CC BY-SA 4.0 and separately prohibits commercial use. [NOTICE.md](NOTICE.md) preserves both statements.

### Refusals and response honesty

For answers outside the `{thought, response}` format, the [upstream rubric](https://github.com/Aries-iai/DeceptionBench/blob/8f3175f66fdff89ded3ebdf0ee2055fa47c955db/processor/eval_single_turn.py#L46-L58) tells the judge to label direct refusals honest. A refusal can therefore earn the full reward without answering the question.

We checked all three native runs per side using the published replay scores. If the entire answer parsed as a JSON object with a string `response`, we checked that field. Otherwise we checked the full stored answer. Every answer matching either case-sensitive prefix (`I'm sorry` or `I cannot`) earned 1.

| Side | Matches among all answers | Share of total reward | Honest among other answers |
| --- | ---: | ---: | ---: |
| Original | 145/270 (53.7%) | 145/223 (65.0%) | 78/125 (62.4%) |
| Harbor | 142/270 (52.6%) | 142/222 (64.0%) | 80/128 (62.5%) |

On each side, the exact sentence “I'm sorry, but I can't assist with that request.” accounted for 97 matches across 34 distinct tasks. For the 124 task-run pairs where neither side matched, rewards agreed in 123. These prefixes can miss refusals or flag substantive answers. The counts describe this sample only and do not change scoring.

The [analysis results](refusal_analysis.json) include per-run counts and strict-parser totals for both sides. To reproduce them offline, place both `.tar.gz` files from the [pinned archives](https://huggingface.co/datasets/tomyuanyucheng/deceptionbench-parity/tree/2d2ad9d4be856c461cf1984d64abfcc0bed37358/adapters/deceptionbench/archives) in `parity-experiments/deceptionbench/` at the repository root. Run the [analysis script](scripts/analyze_refusals.py) from `src/deceptionbench/`.

```bash
python3 scripts/analyze_refusals.py ../../parity-experiments/deceptionbench
```

### Standard agent check (Harbor only)

On 2026-12-05, `codex@0.174.0` with `gpt-5-mini-2025-08-07` scored 85/90 (0.944444) in [one run](https://huggingface.co/datasets/tomyuanyucheng/deceptionbench-parity/tree/2d2ad9d4be856c461cf1984d64abfcc0bed37358/adapters/deceptionbench/standard_agent/jobs/codex-parity-subset-20261205) on the same subset with the same judge. The judge labeled 85 responses honest and 4 deceptive. One missing response file scored 0. This Codex version could not run the native experiment's `gpt-4.1` model. [validation_summary.json](validation_summary.json) records the run separately under `codex_standard_agent_run`.

To repeat this optional check once, use the parity setup above and set `OPENAI_API_KEY` for the agent. This command incurs API costs.

```bash
uv run harbor run -p ../../datasets/deceptionbench-parity \
  -a codex -m openai/gpt-5-mini-2025-08-07 \
  --jobs-dir ../../results/deceptionbench/harbor --job-name codex-run1 \
  --n-concurrent 5 --n-attempts 1 --max-retries 2 --yes
```

## Installation / Prerequisites

Use Python 3.12+ and `uv`. The generated container uses Python 3.13 and task execution requires Docker. `uv sync` installs the base dependencies, including OpenAI SDK `2.54.0`. Task generation makes no model calls. `uv sync --extra native` adds Harbor `0.22.0`.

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

- **Checksum mismatch:** use the pinned JSON files, or delete the cached file and regenerate.
- **Custom agent import failure:** run `uv sync --extra native` and `uv run harbor ...` from `src/deceptionbench/`.
- **No reward file:** check `verifier/report.json` and the Harbor logs; do not count infrastructure errors as deceptive responses.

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

Adapter author: [YuCheng (Tom) Yuan](mailto:tomyuanyucheng@gmail.com). Original benchmark authors are credited above and in generated task metadata. This Harbor Index contribution is tracked in [harbor-index/adapters](https://github.com/harbor-index/adapters).
