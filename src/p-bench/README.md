## P-Bench → Harbor Adapter

**WIP status note:** This README's factual sections (counts, commands,
tables, citation) are filled in with real, measured values from this
adapter. Sections marked `[PENDING HUMAN AUTHORSHIP]` are intentionally
left for the human contributor to write in prose, per contribution policy
— nothing there should be treated as final or AI-authored.

## Overview

[PENDING HUMAN AUTHORSHIP — narrative overview]

Measured facts for reference:
- **222 tasks adapted (the Hard split only)**. P-Easy (203 tasks) is
  excluded per organizer guidance: it is already ~70% saturated by current
  models, making it low-value as a benchmark. 10 statistical-method
  categories are represented in Hard (of 17 total in the full benchmark).
  `--split full`/`--split easy` remain available in the adapter for local
  experimentation but are not part of the published/registered dataset.
- Provenance: Fisher-R1: Training LLM Agents for Reliable Hypothesis
  Testing (arXiv:2608.07437); data at
  https://huggingface.co/datasets/May2222/P-Bench (CC BY 4.0), pinned
  revision `402205db5904b45b3f1f0aca895980f712fd61d3`; code at
  https://github.com/jmu27/FisherR1 @ `968dd38` (no LICENSE file; nothing
  from it is vendored or imported here — see Notes & Caveats).
- Main adaptation note: the oracle is a **reference-output oracle** (writes
  the known-correct answer directly) rather than an executable R analysis
  — disclosed explicitly, not an independent scientific solution.

## What is P-Bench?

[PENDING HUMAN AUTHORSHIP]

Measured facts for reference: given a research question and a CSV dataset,
the task is to select an appropriate statistical test, compute a p-value,
and state a decision (reject / fail to reject H0 at alpha = 0.05). Original
scoring: **Raw** (correct decision) and **Strict** (correct decision AND
|Δz| < 0.5 between predicted and gold p-values in two-tailed z-space,
floored at p = 2.2e-16, z clipped at 10), implemented here from the
paper's metric definition.

## Adapter Features

- Per-file download via `huggingface_hub.hf_hub_download` against a pinned
  HF revision (no full-repo snapshot required unless generating the full
  split).
- Deterministic, registry-safe task naming derived from upstream
  `<category>/<task_name>` IDs.
- `--split {full,easy,hard,parity}`, default `hard` (the published scope).
  `parity` is the frozen 22-task stratified subset of Hard listed in
  `src/p_bench/parity_task_ids.txt` (~9.9%, derived with seed 42,
  largest-remainder apportionment by category) --
  preserves the same ~9.9% fraction originally proposed for the full
  425-task set, now applied to the narrowed 222-task population.
- Per-task Docker environment on `rocker/r-ver:4.4.3` (R version pinned to
  upstream's exact stated requirement); all per-task Dockerfiles are
  byte-identical up to the final per-task `COPY`, so Docker's build cache
  is reused across all 222 task builds.
- Verifier (`tests/grade_pbench.py`): Strict is the reward, Raw is in
  `metrics.json`. A missing/invalid `answer.json` (malformed JSON, non-object
  JSON, a boolean or non-numeric `p_value`, an invalid `decision`) scores 0
  with the reason recorded; `answer.json` must be a regular single-link file
  (symlinks, hard links and FIFOs are rejected). A broken gold key is a
  verifier error, never an agent 0. Numeric strings such as `"0.012"` are
  accepted as p-values.
- Verifier isolation: `[verifier] environment_mode = "separate"`. Grading runs
  in a fresh container from the same image that receives only
  `/workspace/answer.json` (task `artifacts`), so the gold key never exists
  where the agent ran, and a process the agent leaves running cannot read it
  or alter the grader.
- Network: `[agent]` and `[verifier]` use `network_mode = "no-network"`. The
  public P-Bench manifest contains every answer, so agents get no internet;
  Harbor still allows an installed agent's own model endpoint, and other
  endpoints can be added with `--allow-agent-host <host>`.
- Regression tests: `uv run --with pytest pytest tests -q` (instruction example
  parses and scores; all of the invalid-answer cases above; isolation and
  network settings in `task.toml`).
- Parity agent (`pbench_parity_agent.py`, `pbench-parity-agent`): reproduces
  Fisher-R1's `evaluation/run_benchmark.py` loop — upstream's system prompt and
  bare question (not this adapter's `instruction.md`), one persistent R
  session per task with upstream's sink/`R_ERROR` wrapper, and upstream's
  final-answer parsing, written to `answer.json`. `--ak api_mode=completions`
  (default) renders the model's chat template for `/v1/completions`, as
  upstream does; `--ak api_mode=chat` sends the same messages to
  `/v1/chat/completions` (see the parity section). Upstream's
  prompt text and tool schema are read from a local Fisher-R1 checkout
  (`--ak fisher_r1_dir=...`, hash-checked against `968dd38`) rather than
  copied. Needs `openai` (and `transformers` in completions mode) in Harbor's
  Python environment.
- Parity scoring (`score_parity_subset.py`): scores original-side run
  directories and Harbor job directories on exactly the frozen 22 IDs
  (`src/p_bench/parity_task_ids.txt`), denominator 22 on both sides. A rollout
  that finished without a usable answer scores 0. A rollout that did not
  finish (API, container, timeout or verifier error) is listed and the script
  exits 1 without scores, so it is rerun first, as upstream's runner requires.

## Generated Task Structure

```
p-bench/
└── <sanitized-upstream-task-id>/
    ├── task.toml                 # [task].name = "p-bench/p-bench__<id>"
    ├── instruction.md            # research question + output-file contract
    ├── environment/
    │   ├── Dockerfile            # rocker/r-ver:4.4.3 + R deps + dataset.csv
    │   └── dataset.csv           # original task CSV, byte-identical to upstream
    ├── solution/
    │   └── solve.sh              # oracle: writes gold answer.json directly
    └── tests/
        ├── test.sh                # runs grade_pbench.py
        ├── grade_pbench.py        # Raw/Strict grading
        └── answer_key.json        # gold p_value/decision (verifier-only, not agent-visible)
```

The adapter is a `uv`-managed Python package (`harbor-p-bench-adapter`,
import name `p_bench`):
```
adapters/p-bench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── uv.lock
├── pbench_parity_agent.py      # custom parity agent (Fisher-R1 loop)
├── score_parity_subset.py      # Raw/Strict on the frozen 22 parity IDs
├── tests/{test_p_bench.py, test_parity_scoring.py}
└── src/p_bench/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    ├── parity_task_ids.txt     # frozen 22-task parity subset
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/Dockerfile
        ├── solution/solve.sh
        └── tests/{test.sh, grade_pbench.py}
```

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Use oracle agent (reference solution)
uv run harbor run -d p-bench

# Use your specified agent and model
uv run harbor run -d p-bench -a <agent_name> -m "<model_name>"
```
(Only available once the dataset PR to `harbor-datasets` is merged — not
yet done; use the local-path methods below until then.)

### Using Job Configurations

```bash
# From this adapter's directory
uv run harbor run -c run_p-bench.yaml -a <agent_name> -m "<model_name>"

# Or without a config file, pointing at a locally prepared dataset path
uv run harbor run -p datasets/p-bench -a <agent_name> -m "<model_name>"
```

### Running Individual Trial

```bash
uv run harbor trial start -p datasets/p-bench/<task_id>
uv run harbor trial start -p datasets/p-bench/<task_id> -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/p-bench   # this adapter's directory
uv sync
uv run p-bench --output-dir ../../datasets/p-bench
```

Flags: `--output-dir`, `--limit`, `--overwrite`, `--task-ids` (accepts
upstream task_id, sanitized folder name, or full Harbor registry name), and
`--split {full,easy,hard,parity}` (default `hard`, the published scope;
`parity` generates the 22-task stratified subset described above).

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| pbench-parity-agent@0.3.0 | deepseek-v4-1-flash-261214 | Strict pass@1 (%) | 3 | 22 (9.9% of 222) | 62.12 ± 4.01 | 65.15 ± 1.52 |
| pbench-parity-agent@0.3.0 | deepseek-v4-1-flash-261214 | Raw pass@1 (%) | 3 | 22 (9.9% of 222) | 84.85 ± 4.01 | 87.88 ± 1.52 |

Scores are mean ± sample SEM over runs. Per-run values are in
`parity_experiment.json`.

Protocol:

- Tasks: the frozen 22-task subset of Hard in `src/p_bench/parity_task_ids.txt`
  (seed 42, largest remainder by category; `--split parity` reads this file).
- Original side: Fisher-R1's `evaluation/run_benchmark.py` @ `968dd38` with the
  `--api-mode chat` patch, one container per task from the same R image layers.
- Harbor side: `pbench-parity-agent` with `--ak api_mode=chat`. It receives
  upstream's payload (system prompt and bare question), not `instruction.md`.
- Chat adaptation, identical on both sides: the model is not served on
  `/v1/completions`, which upstream uses. The same messages go to
  `/v1/chat/completions`, observations are user turns, thinking is off
  (`reasoning_effort="none"`, the counterpart of upstream's
  `enable_thinking=False`) and no tool schema is sent.
- Settings on both sides: temperature 0.3, top_p 0.9, max_tokens 4096, stop
  `</code>` and `</answer>`, 20 turns, 120 s per R call, client timeout 600 s
  with 3 retries, 1 CPU and 2 GB per task, no internet.
- Before the paid runs, both sides ran all 22 tasks against one scripted mock
  endpoint: all 154 request bodies were identical.
- Order: 5-task sanity check, run 1, then runs 2 and 3, both sides each time.
- Rollouts that did not finish were rerun on either side, never by score.
- `score_parity_subset.py` scores both sides on these 22 IDs. Upstream's
  `evaluate.py` is not used for the subset: it would divide by 222, or by zero
  for the empty Easy split.

Reproduction commands:

```bash
# Original side: see harbor_parity/README.md in the Fisher-R1 fork linked in
# parity_experiment.json (original_parity_repo)

# Harbor side: generate the frozen 22-task parity subset, then run it
cd src/p-bench
uv run p-bench --split parity --output-dir ../../datasets/p-bench-parity
export OPENAI_API_KEY=<key>
PYTHONPATH=. harbor run -p ../../datasets/p-bench-parity \
    -a pbench_parity_agent:PBenchParityAgent -m deepseek-v4.1-flash \
    --ak api_mode=chat --ak endpoint=https://app.ppapi.ai/v1 \
    --ak fisher_r1_dir=<FisherR1 checkout @ 968dd38>
# Rerun only trials that did not finish (error types are listed by the scorer)
PYTHONPATH=. harbor job resume -p <job> -f <error type>

# Score each side on the same 22 IDs (one directory per run)
uv run python score_parity_subset.py original <run1> <run2> <run3>
uv run python score_parity_subset.py harbor <job1> <job2> <job3>
```

## Notes & Caveats

- **Scope: Hard split only, by organizer request.** P-Easy (203 tasks) is
  excluded -- the organizer indicated it is already ~70% saturated by
  current models. This adapter can still generate it locally
  (`--split easy`/`--split full`) for anyone who wants it, but the
  published/registered dataset and the parity runs both cover Hard only.
- **Oracle is reference-output, not an executable analysis.** `solution/solve.sh`
  writes the known-correct `answer.json` directly; it does not run R code.
  The 222/222 oracle therefore shows that generation, the answer key and the
  verifier agree, not that each task is solvable in the image. The image
  build fails if any listed R package cannot be loaded.
- **No internet for agents.** P-Bench's public HF manifest contains each
  task's question, p-value and decision, so the agent phase runs with
  `network_mode = "no-network"` (model endpoint still reachable, see Adapter
  Features). Environments without network-policy support cannot run these
  tasks as-is.
- **The 120 s R limit matters for two parity tasks.** On
  `ols_coefficient_test/v10_simpsons__dfeep__paper_157__task_6` the model often
  fits `lm()` with a 7,839-level factor, which cannot finish in 120 s;
  `ols_coefficient_test/dfeep__paper_187__task_5` times out when it adds a fixed
  effect per firm.
  Upstream aborts such a rollout without a result and asks for a rerun, so both
  sides reran them until they finished. Over three runs that took 27 attempts
  (original) and 24 (Harbor) on the first task, 4 and 10 on the second. Scores
  on these tasks are therefore conditional on the model avoiding slow fits.
- **R version**: upstream's own `evaluation/README.md` states "Requires
  Python 3.12 and R 4.4"; this adapter pins `rocker/r-ver:4.4.3` to match
  exactly.
- **Regenerating into an existing output directory does not prune
  stale tasks.** If you previously generated a different `--split` into
  the same `--output-dir`, task directories from the earlier selection
  that are no longer part of the current selection are not removed
  automatically. Use a fresh `--output-dir`, or delete it first, when
  switching splits.
- **Licensing / provenance**: Fisher-R1's GitHub repository
  (`jmu27/FisherR1`) has no LICENSE file; the dataset is CC BY 4.0 on HF.
  Nothing from the repository is vendored or imported. The verifier
  implements the paper's Strict/Raw definitions, which necessarily match
  upstream `evaluation/evaluate.py` numerically (same floor, transform, cap
  and threshold). The parity agent reproduces upstream's protocol and reads
  upstream's prompt text from a user-supplied checkout instead of copying
  it. Licensing has not yet been confirmed with the Fisher-R1 authors.
  [PENDING HUMAN AUTHORSHIP — any further licensing/attribution notes.]
- [PENDING HUMAN AUTHORSHIP — any additional known limitations.]

## Installation / Prerequisites

```bash
cd src/p-bench
uv sync
```

- Docker installed and running (tasks use `rocker/r-ver:4.4.3`; the shared
  R-package-install layer is cached after the first task build).
- Harbor `0.31.0` from PyPI (tag `v0.31.0` = `harbor-framework/harbor`
  commit `15914b6bf3ada75f581c65bcf7c0715e786c13d7`) was used for the oracle,
  parity and standard-agent runs reported here. The adapter contract's
  compatibility baseline, `99218a4611e3bd76e49ce3b5f977e8c8134ad3ac`, already
  supports the task fields used; runs were not repeated on it.
- Each Docker trial creates its own networks. Docker's default address pools
  hold about 30 networks per host, so keep `-n` well below that on a shared
  machine.
- No API keys or model credentials are required for oracle generation or
  verification — only for real-agent/parity runs.

## Troubleshooting

[PENDING HUMAN AUTHORSHIP]

## Citation

```bibtex
@article{miao2026fisherr1,
  title={Fisher-R1: Training LLM Agents for Reliable Hypothesis Testing},
  author={Miao, Jiacheng and Mu, Jin and Chen, Guanhua and Zou, James},
  year={2026},
  url={https://arxiv.org/abs/2608.07437}
}
```

## Authors & Contributions

This adapter is developed and maintained by
[Yuxin Lu](mailto:yuxinlu@andrew.cmu.edu).

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
