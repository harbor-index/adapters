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
  https://github.com/jmu27/FisherR1 (no LICENSE file detected — no code
  from that repo was copied here; grading/agent-loop behavior was
  reimplemented independently from its documented behavior).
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
floored at p = 2.2e-16, z clipped at 10) — reimplemented here from
documented upstream behavior, not copied code.

## Adapter Features

- Per-file download via `huggingface_hub.hf_hub_download` against a pinned
  HF revision (no full-repo snapshot required unless generating the full
  split).
- Deterministic, registry-safe task naming derived from upstream
  `<category>/<task_name>` IDs.
- `--split {full,easy,hard,parity}`, default `hard` (the published scope).
  `parity` is a documented deterministic 22-task stratified subset of Hard
  (~9.9%, seed 42, largest-remainder apportionment by category) --
  preserves the same ~9.9% fraction originally proposed for the full
  425-task set, now applied to the narrowed 222-task population.
- Per-task Docker environment on `rocker/r-ver:4.4.3` (R version pinned to
  upstream's exact stated requirement); all per-task Dockerfiles are
  byte-identical up to the final per-task `COPY`, so Docker's build cache
  is reused across all 222 task builds.
- Verifier (`tests/grade_pbench.py`) is a standalone, differentially-tested
  reimplementation of the documented Raw/Strict formulas — no Fisher-R1
  code imported.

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
        ├── grade_pbench.py        # Raw/Strict grading (independent reimplementation)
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
└── src/p_bench/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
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

**Not yet run.** Scope confirmed by the organizer 2026-12-07: Hard-only
(222 tasks), Strict reward confirmed as primary metric. Per the
contribution policy, the parity plan below is proposed and awaiting
organizer confirmation on model/endpoint before any real-model or paid
call:

- 22-task frozen stratified subset of Hard (`--split parity`, seed 42,
  category-only stratification -- the difficulty dimension no longer
  applies since the full published scope is Hard-only).
- 3 runs per side, matched model/settings, once an organizer-approved model
  and endpoint are confirmed.
- **Open question for the organizer:** upstream's `evaluation/run_benchmark.py`
  calls an OpenAI-compatible **`/completions`** endpoint (not chat),
  rendering the prompt via `tokenizer.apply_chat_template(...)`. This needs
  either a completions-compatible model on the 2077AI endpoint, or an
  identical, symmetrical chat-mode adaptation applied to both the
  original-side runner and the Harbor custom agent.
- A no-model mock-endpoint precheck of the Harbor custom agent (see
  `tests/parity_precheck/` in the project repo, not part of this public
  tree yet) has passed on 1 Hard task: system prompt, question prompt, and
  sampling params all exact-match the expected upstream payload.

No `original_runs`/`harbor_runs` values exist yet; `parity_experiment.json`
reflects that (nulls, not placeholder numbers). This table is unfilled by
design — it will be populated with measured `mean ± sample SEM` once real
runs are approved and completed:

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| *(not yet run — awaiting organizer approval)* | | | | 222 (100%, Hard) / 22 (parity, 9.9%) | | |

Reproduction commands (once approved):
```bash
# Original-side: pinned Fisher-R1 fork/commit (TBD once a fork is made)

# Harbor-side: generate the frozen 22-task parity subset, then run it
cd src/p-bench
uv run p-bench --split parity --output-dir ../../datasets/p-bench-parity
uv run harbor run -p ../../datasets/p-bench-parity -a <agent> -m "<model>"
```

## Notes & Caveats

- **Scope: Hard split only, by organizer request.** P-Easy (203 tasks) is
  excluded -- the organizer indicated it is already ~70% saturated by
  current models. This adapter can still generate it locally
  (`--split easy`/`--split full`) for anyone who wants it, but the
  published/registered dataset and the parity plan both target Hard only.
- **Oracle is reference-output, not an executable analysis.** `solution/solve.sh`
  writes the known-correct `answer.json` directly; it does not run R code.
  This is disclosed per the agent guide's requirement, not hidden.
- **R version**: upstream's own `evaluation/README.md` states "Requires
  Python 3.12 and R 4.4"; this adapter pins `rocker/r-ver:4.4.3` to match
  exactly.
- **Regenerating into an existing output directory does not prune
  stale tasks.** If you previously generated a different `--split` into
  the same `--output-dir`, task directories from the earlier selection
  that are no longer part of the current selection are not removed
  automatically. Use a fresh `--output-dir`, or delete it first, when
  switching splits.
- **Licensing**: Fisher-R1's GitHub repository (`jmu27/FisherR1`) has no
  detected LICENSE file. No code from it is redistributed here; grading
  and the agent-facing task contract were reimplemented independently from
  its documented, publicly-observable behavior. [PENDING HUMAN AUTHORSHIP —
  any further licensing/attribution notes the organizer requires.]
- [PENDING HUMAN AUTHORSHIP — any additional known limitations.]

## Installation / Prerequisites

```bash
cd src/p-bench
uv sync
```

- Docker installed and running (tasks use `rocker/r-ver:4.4.3`; the shared
  R-package-install layer is cached after the first task build).
- Harbor `0.27.0` (pinned compatibility baseline commit
  `99218a4611e3bd76e49ce3b5f977e8c8134ad3ac` in `harbor-framework/harbor`;
  re-verify at install time since Harbor is a moving target).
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

[PENDING HUMAN AUTHORSHIP — add the 2077AI acknowledgement once parity
experiments have actually used their API, per
`adapters/parity_api_instructions.md`.]
