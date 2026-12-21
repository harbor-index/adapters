# DARE-Bench → Harbor Adapter

## Overview

DARE-Bench evaluates whether an LLM agent can carry out data-science work: follow a prescribed
machine-learning pipeline exactly, build a good predictive model, or forecast a time series, by
writing and running Python against real Kaggle-derived data. This adapter covers the **public
evaluation release** of [Snowflake-Labs/dare-bench](https://github.com/Snowflake-Labs/dare-bench):
162 entries, each with two question variants, giving **324 Harbor tasks**.

| Task type | v1 | v2 | Entries | Harbor tasks |
| --- | --- | --- | ---: | ---: |
| classification | instruction following (IF), exact match | ML modeling (MM), macro-F1 | 68 | 136 |
| regression | instruction following (IF), `numpy.allclose` | ML modeling (MM), clipped R² | 42 | 84 |
| time series | exogenous-feature forecasting (XF), clipped R² | canonical forecasting (CF), clipped R² | 52 | 104 |
| **Total** | | | **162** | **324** |

The released set is the paper's "strictly open-sourceable subset" (Appendix, Table "Performance
on the Strictly Open-Sourceable Subset"). The paper's 352-task full benchmark and its training
data are not part of this adapter. Code is Apache-2.0; each dataset keeps its original Kaggle
license (`LICENSE/kaggle_license_test.csv` upstream; recorded per task in `task.toml`).

Adaptation changes, all kept minimal:
- The original question is used verbatim, after a one-paragraph preamble that says where the files
  are (`/workspace`) and where `prediction.csv` goes.
- The agent runs in a container whose Python packages mirror the data-science subset of
  SandboxFusion's Python runtime, the sandbox the paper evaluates in.
- Scoring uses upstream's `scripts/evaluation.py`, copied verbatim.

## What is DARE-Bench?

DARE-Bench (Shu et al., ICLR 2026, [arXiv:2602.24288](https://arxiv.org/abs/2602.24288)) is a
"training-focused" data-science agent benchmark with verifiable ground truth. Each task gives a
natural-language question, a `metadata.txt` describing the dataset, and train/test files
(CSV, Parquet or multi-table SQLite).

- **Instruction-following** questions spell out filtering ranges, features, imputers, encoders,
  the model and its random seed. The agent's predictions must equal those of upstream's
  reference-solution code; 20% of the training rows carry injected out-of-range noise that the
  stated filters remove.
- **Modeling and forecasting** questions only state the goal and are scored against held-out
  labels.

Scores are reported per category as a percentage; a missing prediction counts as 0.

## Adapter Features

- **One task per (entry, variant).** The agent sees exactly that variant's `needed_files` plus
  `metadata.txt`.
- **Isolated grading.** The verifier runs in a separate, fresh copy of the task image
  (`[verifier] environment_mode = "separate"`); only `/workspace/prediction.csv` is carried over as
  an artifact. Changes the agent makes to packages, the interpreter or other files cannot affect
  the score.
- **Hidden material stays in `tests/`.** Held-out labels, the clean training split, and the
  reference-solution code are never in the agent image.
- **Faithful IF labels.** As upstream does with `force_simulate=true`, the verifier generates
  the IF label at verification time inside the task container. It runs upstream's reference
  code, rendered from `all_metadata.json` exactly as `generate_reference_solution_code()`
  renders it, on the clean split. The label is produced by the same packages the agent used.
  (Upstream's README notes these labels are environment-dependent.) Upstream's live harness renders
  `utils.GT_GENERATION_TEMPLATE` rather than `reference_solution.REFERENCE_SOLUTION_TEMPLATE`; the two
  differ only in logging, an unused evaluation block (validation files carry no target) and extra
  return-dict entries. Preprocessing, training and prediction code are identical.
- **Verbatim upstream scorer.** `tests/dare_evaluation.py` is a byte-identical copy of
  upstream `scripts/evaluation.py`, with the same row alignment (`row_id` or composite keys for
  CF), metrics and multi-target averaging. A malformed or missing `prediction.csv` scores 0.
- **One scoring fix: duplicate keys.** Upstream's evaluator joins the prediction to the ground
  truth on the identifier columns and only checks that the row count matches, so a prediction
  that repeats one key can stand in for a key it never predicted (ground truth rows 1 and 2,
  prediction row 1 twice, scores 1.0). `verify.py` rejects predictions with duplicate keys
  (score 0, `duplicate_prediction_keys`) before calling the unchanged evaluator. With unique keys,
  upstream's row-count check then guarantees every ground-truth key is predicted. Extra keys that
  aren't in the ground truth are still ignored, as upstream does. The same check is in the
  original-side runner of the parity fork; run on the same correct, duplicate, missing, extra
  and composite-key fixtures as `tests/test_verifier.py`, both sides give identical scores. None
  of the 324 oracle or 89 codex predictions has duplicate keys; the parity runs predate saving
  predictions, so they could not be regraded (see Parity).
- **Fixture errors are not scored.** `verify.py` loads and checks the trusted inputs first
  (reference-code label, label file, metadata, supported task type and variant, target and
  identifier columns, and target values that can be scored: no missing class labels, finite
  numbers for regression and time series, and at least two rows where the metric is R²). If any
  of that fails, it exits 1 without writing a reward, so the trial shows up as an exception and
  not a 0. A non-finite final reward is handled the same way. Anything that goes wrong after
  that comes from the prediction and scores 0, as upstream counts it.
- **Pinned runtime.** Python 3.10 with SandboxFusion's pins (scikit-learn 1.4.0, pandas 2.2.0,
  numpy 1.26.3, scipy 1.11.4, statsmodels, xgboost, lightgbm, catboost, pmdarima, torch CPU, …)
  plus pyarrow for the Parquet entries. BLAS threads are fixed to 1.
- **Parity agent.** `dare_bench.dare_parity_agent:DAREBenchParityAgent` ports upstream's agent
  loop for matched comparisons (see Parity).

## Generated Task Structure

```
dare-bench/
├── {file_path}-{v1|v2}/
│   ├── task.toml                  # metadata: variant, family, metric, dataset license
│   ├── instruction.md             # preamble + original question (verbatim)
│   ├── environment/
│   │   ├── Dockerfile             # python:3.10-slim + SandboxFusion data-science pins
│   │   ├── requirements.txt
│   │   └── workspace/             # needed_files for this variant + metadata.txt
│   ├── solution/
│   │   ├── solve.sh
│   │   ├── spec.json              # pipeline parameters stated in the question
│   │   └── if_solver.py | mm_solver.py
│   └── tests/
│       ├── test.sh                # writes /logs/verifier/reward.txt
│       ├── verify.py
│       ├── dare_evaluation.py     # verbatim upstream scripts/evaluation.py
│       ├── spec.json, metadata.json
│       ├── labels/                # MM/XF/CF: released ground truth
│       └── reference/             # IF: reference_solution.py + clean train split + val split
```

Adapter code:
```
src/dare-bench/
├── README.md, adapter_metadata.json, parity_experiment.json, pyproject.toml, run_dare-bench.yaml
├── tests/test_adapter.py         # generation; needs DARE_SOURCE_DIR, else skipped
├── tests/test_verifier.py        # verify.py on small fixtures; runs anywhere
├── tests/test_parity_agent_safety.py  # sandbox hardening; the shell test needs harbor + openai
└── src/dare_bench/
    ├── adapter.py, main.py
    ├── dare_parity_agent.py       # port of the original agent loop (parity)
    ├── sandbox_executor.py        # in-container stand-in for SandboxFusion /run_code
    └── task-template/
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:
```bash
harbor run -d snowflake-labs/dare-bench                         # oracle
harbor run -d snowflake-labs/dare-bench -a <agent> -m "<model>"
```

### Using Job Configurations

```bash
harbor run -c src/dare-bench/run_dare-bench.yaml            # oracle by default
harbor run -p datasets/dare-bench -a <agent> -m "<model>"
harbor job resume -p /path/to/jobs/directory
```

### Running Individual Trial

```bash
harbor trial start -p datasets/dare-bench/<task_id>
harbor trial start -p datasets/dare-bench/<task_id> -a <agent> -m "<model>"
```

## Usage: Create Task Directories

The adapter reads a local checkout of the upstream repository (data are in Git, about 1.6 GB):

```bash
git clone --filter=blob:none --sparse https://github.com/Snowflake-Labs/dare-bench.git
git -C dare-bench sparse-checkout set scripts data/eval LICENSE
git -C dare-bench checkout 01447145304c67b861a004ada6d86f29640de61a

cd src/dare-bench
uv sync
uv run dare-bench --source-dir /path/to/dare-bench --output-dir ../../datasets/dare-bench
uv run dare-bench --source-dir /path/to/dare-bench --output-dir ../../datasets/dare-bench-parity --split parity
```

Flags: `--output-dir`, `--limit`, `--overwrite`, `--task-ids <file_path>-v1 ...`, `--source-dir`
(required), `--split full|parity`, `--variant all|v1|v2`. Task ids are the upstream `file_path`
(lowercased, unsafe characters replaced by `-`) plus `-v1`/`-v2`. The parity split is a fixed,
seeded sample of 5 tasks from each of the six categories (30 tasks), drawn before any model run.
All six samples are drawn before any `--variant` filter, so generating v1 and v2 separately gives
the same tasks. The 30 tasks come from 29 distinct upstream entries; only the monthly retail
sales entry appears in both variants. So v1 and v2 are effectively two separate samples, and a
v1-vs-v2 difference would partly reflect which entries were drawn. The parity comparison is per
category, and each category is a single variant.

## Comparison with Original Benchmark (Parity)

Setup (identical on both sides):
- **Original:** upstream harness (`scripts/run_agentic_reason.py`) at commit
  `01447145304c67b861a004ada6d86f29640de61a`, with the Hydra overrides from
  `scripts/run_parallel_datasci_auto.sh` (`max_turn=5`, `tool.python_executor.timeout=200`,
  `force_simulate=true`, reasoning effort `high`), run through
  `harbor_parity/run_original.sh` in the fork
  ([macabdul9/dare-bench](https://github.com/macabdul9/dare-bench/tree/d6c21a593c4dc189baa02b520199be2c08ee857c), branch `harbor-parity`, commit `d6c21a5`). Code runs in a SandboxFusion-compatible `/run_code` service
  built from the same package pins as the Harbor task image.
  - **GPT-6 patch:** upstream only sends `gpt-o4-mini`, `gpt-o3` and `gpt-5` through its
    Responses API client. A small patch to `models.py`, `remote_llm.py` and `python_executor.py`
    (5 lines changed) routes `gpt-6*` names down the same path; the gpt-5 branch's rename of the model to `gpt-5`
    is dropped so the requested model is the one called. Nothing else in the agent changes.
  - **DeepSeek patch:** upstream rejects DeepSeek names ("Unsupported remote model"). Three
    one-line patches (`models.py`, `python_executor.py`, `agentic_reason/utils.py`) add `deepseek`
    to the existing generic chat-completions branches that `gpt-4*`-style and Qwen names take.
- **Harbor:** `dare_bench.dare_parity_agent:DAREBenchParityAgent`, a port of the same loop
  (v1.4.0 for both models' parity runs; it differs from v1.3.0, used in the earlier gpt-6.1-sol set, only in how the chat path
  echoes the assistant message, so it matches upstream's openai 1.109.1 client field for field. The current v1.4.1 only
  hardens the sandbox (below); both versions handle every file name in the 180 Harbor parity trajectories the same way). It implements both upstream API paths: chat completions (`max_tokens=16384,
  temperature=0.7, top_p=0.8`) and the Responses API used for reasoning models
  (`max_output_tokens=16384`, `reasoning={"effort": "high", "summary": "auto"}`,
  `text={"verbosity": "medium"}`, no sampling parameters). The verbatim question is the only user
  message; the `python_executor` schema, description and error strings match upstream; runs are
  stateless with explicit `files_to_load`/`files_to_save`; 200 s per call, 5 turns.
  - **Sandbox isolation:** upstream runs model code in a separate SandboxFusion container that
    holds only the loaded files. The Harbor agent reproduces this inside the task container by
    running each call as an unprivileged user in a fresh directory, with `/workspace` and the
    agent's private directory at mode 700. Code therefore sees only what it loaded, and results
    reach `/workspace` only through `files_to_save`. Model-chosen file names never reach a shell
    unquoted, and only regular files owned by the sandbox user are copied back (a symlink or a link to
    another user's file counts as not produced), so model code cannot use the tool to run commands or
    read files as root. SandboxFusion runs code as root, so `/mnt` is
    left world-writable (sticky): models that write to `/mnt/data` succeed on both sides.
- **Checked offline:** with a scripted mock endpoint, the two sides send JSON-identical requests
  (including tool results) on both API paths, and score the same. Rechecked on the chat path with
  the DeepSeek model name before the DeepSeek runs.

Results: fixed seeded split of 30 tasks (5 per category, `parity_task_ids.txt`), 3 runs per side,
mean ± sample SEM over run means, with two models, on Harbor 0.27.0. gpt-6.1-sol was served through an
OpenAI-compatible LiteLLM gateway (the name is the gateway's alias; no dated snapshot id is exposed),
DeepSeek V4.1 Flash through the SAIL API.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| dare-bench-parity-agent@1.4.0 | gpt-6.1-sol | mean reward | 3 | 30 of 324 | 0.764 ± 0.008 | 0.770 ± 0.027 |
| dare-bench-parity-agent@1.4.0 | deepseek-ai/DeepSeek-V4.1-Flash-1017 | mean reward | 3 | 30 of 324 | 0.289 ± 0.022 | 0.300 ± 0.019 |

### gpt-6.1-sol

Final runs (2026-12-16), scored with the duplicate-key check on both sides; no exceptions or
harness crashes. Per run: original 0.748 / 0.775 / 0.770; Harbor 0.791 / 0.717 / 0.804. The run
ranges overlap overall and in every category.

| Category (5 tasks each) | Original | Harbor |
| --- | ---: | ---: |
| classification IF | 1.000 ± 0.000 | 1.000 ± 0.000 |
| classification MM | 0.507 ± 0.003 | 0.506 ± 0.006 |
| regression IF | 1.000 ± 0.000 | 0.933 ± 0.067 |
| regression MM | 0.676 ± 0.066 | 0.727 ± 0.019 |
| time series XF | 0.764 ± 0.105 | 0.817 ± 0.056 |
| time series CF | 0.639 ± 0.058 | 0.639 ± 0.112 |

With 5 tasks per category the per-category numbers are noisy: a single task moves a category
mean by 0.2, and a run with no prediction scores 0. The one Harbor regression IF miss, for
example, is a run that ended without saving a prediction. The differences go both ways.

MSE between the two sides (per-task means over 3 runs, 30 tasks): 0.0180 (RMSE 0.134, MAE
0.066). Comparing individual runs task by task gives 0.065 between the sides, against 0.065
between runs of the original harness and 0.075 between Harbor runs. 86 of 90 Harbor runs saved a
prediction, and none has duplicate keys.

**Shared `/mnt` on the original side.** The original runner uses one sandbox container per run,
as upstream's single SandboxFusion service does. Each call gets a fresh working directory, and
`files_to_save` is fetched only from it, but `/mnt` used to be shared by every task in the run.
Models often write a copy of their prediction to `/mnt/data`, and in a first attempt at this
rerun two original-side tasks printed a `prediction.csv` another task had left there (neither used it,
but each spent a turn on it). The runner's sandbox (`dare-parity-sandbox:2`) now gives each call
its own empty `/mnt`, and the original side was rerun with it; in those runs no task sees another
task's files. Across all original-side trajectories, no task reads back a `/mnt` file from one of
its own earlier calls, so per-call isolation behaves like the Harbor side, where each task has
its own container. The Harbor side wasn't affected, so its runs from the same day are used. The
Harbor runs finished at 18:46 UTC and the original reruns ran 18:49–19:47 UTC.

**Earlier set.** The first gpt-6.1-sol parity (2026-11-20, agent v1.3.0) gave original
0.791 ± 0.017 (0.809 / 0.808 / 0.756) and Harbor 0.801 ± 0.005 (0.792 / 0.803 / 0.809), also
overlapping in every category. It was scored before the duplicate-key check, with the shared
`/mnt`, and its predictions weren't kept (upstream doesn't save them, and those Harbor runs
predate the artifact copy). In its run 3, 7 original-side tasks saw another task's file in
`/mnt/data` while listing directories; none read it, and their scores are in line with runs 1–2.

### DeepSeek V4.1 Flash

`deepseek-ai/DeepSeek-V4.1-Flash-1017` on the chat-completions path (temperature 0.7, top_p 0.8,
max_tokens 16384), scored with the duplicate-key check on both sides. Per run: original
0.267 / 0.333 / 0.267; Harbor 0.333 / 0.300 / 0.267. The run ranges overlap overall and in every
category.

| Category (5 tasks each) | Original | Harbor |
| --- | ---: | ---: |
| classification IF | 0.733 ± 0.067 | 0.733 ± 0.067 |
| classification MM | 0.000 ± 0.000 | 0.000 ± 0.000 |
| regression IF | 0.933 ± 0.067 | 1.000 ± 0.000 |
| regression MM | 0.000 ± 0.000 | 0.000 ± 0.000 |
| time series XF | 0.067 ± 0.067 | 0.067 ± 0.067 |
| time series CF | 0.000 ± 0.000 | 0.000 ± 0.000 |

Scores are low because, within upstream's 5-turn budget, DeepSeek usually keeps exploring the data
and never saves a prediction. On each side, 66 of 90 runs ended at the turn limit and 61 of 90
wrote no prediction. Both sides also hit the same failure: a run that
prints a very large table overflows the model's 1M-token context and the API rejects the request
(2 Harbor runs, 1 original run), which scores 0 on both sides. No Harbor trial raised an
exception, and none of the 29 saved Harbor predictions has duplicate keys. These original-side runs
used the shared-`/mnt` sandbox, but no DeepSeek run wrote anything to `/mnt`.

MSE between the two sides (per-task means over 3 runs): 0.0185 (RMSE 0.136, MAE 0.056).
Comparing individual runs task by task gives 0.063 between the sides, against 0.067 between
runs of the original harness and 0.067 between Harbor runs.

**Standard CLI agent (Harbor only).** To show the tasks work outside the custom loop, codex was run
on the same split: `codex@0.171.0` + gpt-6.1-sol scores **0.806 ± 0.009** (0.817 / 0.815 / 0.788;
1 agent timeout in 90 trials). Codex has a full shell and no turn limit, so this is not comparable to
the original harness or the paper.

```bash
harbor run -p datasets/dare-bench-parity -a codex -m openai/gpt-6.1-sol -n 4
```

Reproduce:
```bash
# Original side (https://github.com/macabdul9/dare-bench, branch harbor-parity)
DARE_DATA=/path/to/dare-bench OPENAI_API_KEY=... OPENAI_BASE_URL=... \
  harbor_parity/run_original.sh parity_task_ids.txt gpt-6.1-sol run1 out/original-run1
#   (DeepSeek: model deepseek-ai/DeepSeek-V4.1-Flash-1017, OPENAI_BASE_URL=https://api.sailresearch.com/v1)

# Harbor side
PYTHONPATH=src/dare-bench/src OPENAI_API_KEY=... OPENAI_BASE_URL=... \
  harbor run -p datasets/dare-bench-parity -a dare_bench.dare_parity_agent:DAREBenchParityAgent \
  -m openai/gpt-6.1-sol -n 8          # or -m openai/deepseek-ai/DeepSeek-V4.1-Flash-1017
```

Links:
- Original benchmark: https://github.com/Snowflake-Labs/dare-bench
- Original-side fork: https://github.com/macabdul9/dare-bench/tree/harbor-parity
- Adapter PR: https://github.com/harbor-index/adapters/pull/46
- Dataset PR: https://huggingface.co/datasets/harborframework/harbor-datasets/discussions/70
- Parity results: https://huggingface.co/datasets/harborframework/parity-experiments/discussions/305 (files at https://huggingface.co/datasets/macabdul9/dare-bench-parity-experiments until the shared dataset accepts uploads; see https://github.com/harbor-framework/adapters/issues/129)

Reference point (paper appendix, open-sourceable subset = this release, 3 runs): gpt-4.1 scores
class-IF 55.39, class-MM 57.75, reg-IF 50.00, reg-MM 57.68, time-XF 41.19, time-CF 6.81.

### Oracle

`solution/solve.sh` uses only the files in `/workspace`.

- **IF tasks (110):** `if_solver.py` performs the stated pipeline and reproduces the reference
  output exactly: **110/110 = 1.0**. It handles two data details the question leaves implicit:
  - boolean ranges `[False, True]` apply to columns stored as `0/1` strings;
  - one entry stores numeric-coded categoricals as strings in training but floats in validation,
    so training is cast to the validation dtype.
- **MM/XF/CF tasks (214):** these are scored by macro-F1 or clipped R² against real held-out
  values, so no legitimate solution reaches 1.0. `mm_solver.py` is a gradient-boosting baseline
  that never reads labels. Following merged adapters with continuous rewards (MLGym-Bench,
  SLDBench, FrontierCS, AlgoTune), the oracle is reported with its real scores. The verifier is
  separately checked by replaying each label file as the prediction, which scores 1.0 on all 324
  tasks.

| Category | Tasks | Oracle mean reward |
| --- | ---: | ---: |
| classification IF | 68 | 1.000 |
| regression IF | 42 | 1.000 |
| classification MM | 68 | 0.716 |
| regression MM | 42 | 0.667 |
| time series XF | 52 | 0.483 |
| time series CF | 52 | 0.215 |

Full run: 324 trials, 0 exceptions, about 14 min at 12-way concurrency (local Docker, separate verifier).
Run on Harbor 0.26.0 and again on 0.27.0 (latest stable), with identical rewards on all 324 tasks.
A NOP agent (no action) scores 0 on all 324 tasks with 0 exceptions.
Run artifacts (Harbor 0.27.0, verifier with the duplicate-key check; a rerun after the label-value
check gave identical rewards on all 324 tasks and NOP 0 on all 324):
[oracle](https://huggingface.co/datasets/macabdul9/dare-bench-parity-experiments/tree/main/adapters/dare-bench/oracle/oracle-harbor-0.27.0-final),
[NOP](https://huggingface.co/datasets/macabdul9/dare-bench-parity-experiments/tree/main/adapters/dare-bench/oracle/nop-harbor-0.27.0-final).

**Daytona check.** A 12-task oracle subset (two per category, covering CSV, Parquet and SQLite and
the largest datasets) gives rewards identical to local Docker on all 12, and three parity-agent
tasks run cleanly on Daytona (0 exceptions). Task resources (4 vCPU / 8 GiB / 10 GiB) fit Daytona's
default per-sandbox limit; the full local oracle gives identical rewards at 8 GiB and 16 GiB.

## Notes & Caveats

- **Environment sensitivity of IF labels.** Upstream labels depend on the package versions.
  Moving from scikit-learn 1.5.2 to SandboxFusion's 1.4.0 changed 4 of 110 labels. The adapter
  therefore generates labels in the agent's own container at verification time. Two independent
  generations were byte-identical.
- **Paper vs. code.** The paper says greedy decoding; on the chat-completions path the code sends
  temperature 0.7 (the script's 0.0 is replaced by `temperature or 0.7`). Reasoning models on the
  Responses API get no sampling parameters.
  The tool description advertises "up to 5" invocations (`max_turn`), not the "3" printed in the
  paper's appendix example.
- **Tool errors and crashes.** A failed tool call (missing or unsafe file in `files_to_load`,
  oversized file, bad arguments) returns upstream's error message to the model and the episode
  continues. Upstream's harness itself crashes, scoring 0, only on invalid tool-call JSON on the
  chat-completions path, non-object JSON arguments, an unexpected response shape, or an API
  error (no retry). The parity agent reproduces those cases by ending the episode and removing
  `prediction.csv`.
- **Standard CLI agents** (Claude Code, Codex, …) work on these tasks with a normal shell (see the
  codex run under Parity); that is a different setting from the 5-turn, 200 s tool budget and is not
  comparable to paper numbers. On a rate-limited endpoint keep concurrency low: codex issues many
  requests per trial.
- **Held-out labels are public.** MM, XF and CF labels are real held-out rows of public Kaggle
  datasets, and `metadata.txt` keeps upstream's dataset description. Tasks allow network access
  (agents need it to reach their model API, and upstream's sandbox is not network-restricted), so an
  agent could in principle fetch the source dataset. Treat unusually high MM/XF/CF scores with
  suspicion and check trajectories for downloads.
- **Image size:** about 2.5 GB (torch CPU, xgboost, catboost, lightgbm). The build layers are
  shared across tasks.
- **Data licenses:** CC-BY-SA, CC-BY-NC(-SA), ODbL and others apply to some entries; see
  `dataset_license` in each `task.toml`.

## Installation / Prerequisites

- Docker, Harbor (`uv tool install harbor`; tested on 0.26.0 and 0.27.0), Python 3.11+ with `uv`.
- `cd src/dare-bench && uv sync`.
- A dare-bench checkout (see Usage).
- Parity runs need `OPENAI_API_KEY` and, for a compatible endpoint, `OPENAI_BASE_URL`.

## Troubleshooting

- *Verifier exits non-zero with "Infrastructure error":* the IF reference code failed to run;
  check `/logs/verifier/reference_run.log`. This is a fixture problem, not an agent failure.
- *"all predefined address pools have been fully subnetted":* with the separate verifier each
  trial uses two Docker networks, and Docker's default pool holds about 30. Keep `-n` at 12 or
  below on local Docker, or enlarge `default-address-pools` in `/etc/docker/daemon.json`.
- *Slow first build:* the shared Python layer installs about 2 GB of wheels; later tasks reuse it.

## Citation

```bibtex
@inproceedings{shu2026darebench,
  title={DARE-Bench: Evaluating Modeling and Instruction Fidelity of LLMs in Data Science},
  author={Shu, Fan and Wang, Yite and Wu, Ruofan and Liu, Boyi and Yao, Zhewei and He, Yuxiong and Yan, Feng},
  booktitle={International Conference on Learning Representations},
  year={2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by Abdul Waheed (Carnegie Mellon University, abdulw@cs.cmu.edu) for Harbor-Index v2.0.

**Issues and Contributions:**
- Submit issues and pull requests to the adapters repository.

## Acknowledgement

> API inference compute for the parity experiments was provided through Carnegie Mellon University's AI gateway.
