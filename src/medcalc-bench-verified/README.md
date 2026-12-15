# MedCalc-Bench Verified → Harbor

## Overview

Full public test split: 1,100 cases, 55 calculators, 20 cases each. No training
or one-shot examples are adapted. Full Docker reference validation is complete.
Three matched live-model parity runs are complete; registry publication remains pending; the keyless standard-agent integration smoke passed with the pinned Qwen3 4B route.

## What is MedCalc-Bench Verified?

A corrected release of the NeurIPS 2024 MedCalc-Bench medical-calculation benchmark.
Each case has a patient note, question, clinical calculator, reference answer,
explanation and original grading bounds. Source:
https://github.com/nikhilk7153/MedCalc-Bench-Verified

Pinned source revision: `801592132bfd833f049b517a4e013e00a5fc40fa`.
The generator checks SHA-256 for the dataset, scorer and prompt source before use.
Dataset licensing is CC-BY-SA 4.0; attribution and source provenance remain in
this documentation and task metadata, outside the agent-visible workspace.

## Adapter Features

- Stable names based on original row numbers, full test split, deterministic CI shards.
- Original `check_correctness` function loaded from its AST without unused imports.
- Inclusive decimal bounds, Python integer rounding, date and gestational-age behavior retained.
- Untrusted numeric answers accept only bounded arithmetic, not Python calls or attributes.
  This deliberate input-safety restriction is the only scorer-language change; validated
  ordinary answers and boundary values are checked against the unrestricted original.
- Standard CLI agents receive the original patient note and question with a single
  output-file instruction. The native bridge reconstructs the pinned upstream
  controller messages from those fields and also accepts historical task instructions.
- Separate verifier, explicitly collected answer file, no gold files in the agent image.
- The native Harbor bridge preserves upstream chat messages and the 20-turn controller.
  Both parity sides use a fresh, credential-free Docker worker for each model code
  block. The host owns the API connection and Harbor receives only the final answer.
- Oracle replays the published reference answer. It checks packaging/grading, not
  independent clinical correctness of the published answer or a reconstructed calculation.

## Generated Task Structure

```
case-<row>/
  task.toml
  instruction.md
  environment/Dockerfile
  solution/solve.sh
  solution/answer.txt
  tests/Dockerfile
  tests/test.sh
  tests/grade.py
  tests/grading.py
  tests/upstream_evaluate.py
  tests/gold.json
```

Each role has its own Dockerfile. Only the verifier image contains grading code and gold data; the agent image contains neither. Answer artifacts are materialized at
`/workspace/answer.txt` in the fresh verifier, per the pinned Harbor runtime.

## Run Evaluation / Harness

After the team publishes the dataset, use `harbor run -d medcalc-bench-verified/medcalc-bench-verified`; until then use `harbor run -p` for local evaluation. The proposed release tags are `v1.0`
for the full dataset and `parity` for the frozen subset.

For local reproduction, from this directory:

```bash
uv sync --locked
uv run medcalc-bench-verified --output-dir datasets/medcalc-bench-verified
uv run harbor run -p datasets/medcalc-bench-verified -a oracle -n 2 --max-retries 0
uv run harbor run -p datasets/medcalc-bench-verified -a nop -n 2 --max-retries 0
```

Compatibility/runtime pin: Harbor `99218a4611e3bd76e49ce3b5f977e8c8134ad3ac` (0.23.0).
Container base: `python:3.12.12-slim-bookworm`; the first workflow records actual
build logs. The parity plan pins the evaluation image digest. Docker with Compose
is required. Agent setup can install tools. During the trial, the agent uses an
empty network allowlist so it cannot retrieve the public answer data. For a CLI
that calls a model from inside the container, pass only the inference hostname
with `--allow-agent-host` (for example, `--allow-agent-host api.openai.com`).
Use a backend that supports switching the agent network policy after setup.
The separate verifier starts and stays offline.

To verify the current native bridge without a model key, run the same smoke
test used in CI on a Docker host:

```bash
bash scripts/smoke_native.sh /tmp/medcalc-native-smoke
```

The output directory must be new. The test verifies real container execution
with scripted replies, grading, and the captured answer and trace on three cases.

## Usage: Create Task Directories

```bash
uv run medcalc-bench-verified --output-dir /tmp/tasks
uv run medcalc-bench-verified --output-dir /tmp/pilot --limit 5
```

The CLI also accepts `--task-ids 1 2`, `--overwrite`, `--cache-dir`, and deterministic
`--shard-index K --shard-count N`. Unknown IDs, invalid shards, nonpositive limits,
modified cached inputs and unintended overwrites fail explicitly.

## Comparison with Original Benchmark (Parity)

The 55-case paired cohort draws one row per calculator from the pinned
20-row groups. The draw uses Python's `random.Random(1331887535)` with
calculator IDs and within-group row IDs ordered numerically. The seed was
chosen before evaluating this cohort. The plan records both the seed and
selected IDs and both sides reuse it across stages. The five pilot IDs are
kept separately and are not forced into the cohort.

Generate the exact formal cohort with:

```bash
uv run --locked medcalc-bench-verified --split parity --output-dir datasets/medcalc-bench-verified-parity
```

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---:|---:|---:|---:|
| medcalc-native@801592132bfd833f049b517a4e013e00a5fc40fa+bridge-0.2 | deepseek-v4.1-flash | Accuracy (%) | 3 | 55 (5%) | 44.2424 ± 4.2424 | 41.2121 ± 2.1852 |

| Round | Original | Harbor |
|---|---:|---:|
| 1 | 28/55 | 22/55 |
| 2 | 20/55 | 21/55 |
| 3 | 25/55 | 25/55 |

All six sides have exactly the same 55 distinct frozen row IDs, with binary rewards. The original range is 36.36–50.91%; Harbor is 38.18–45.45%; the ranges overlap. This meets the range criterion, not a formal equivalence test. The earlier 110-case selection is retained for pre-publication validation only.

[Round 1](https://github.com/mimosapudical/adapters/actions/runs/46588199408), [Round 2](https://github.com/mimosapudical/adapters/actions/runs/46616140814), [Round 3 and cumulative raw evidence](https://github.com/mimosapudical/adapters/actions/runs/46616363474). The third artifact includes all stages, plan, source-file hashes and comparison.json. See Notes & Caveats for actual recorded usage, billing limitations and publication links.

To prepare a full-test plan, run `uv run python -m medcalc_bench_verified.parity
prepare --full-test --output full-test-plan.json` on one line. This freezes all
1,100 original test IDs and keeps the same five pilot IDs. Fill in the confirmed
plan fields, then use the same paired commands below with this plan. A full test
round runs 1,100 cases on each side. Use `--through-run 1` for the first full
round, and see `run-1/original/result.json` and `run-1/harbor-summary.json` for
its scores. The full-test run requires a persistent host and a model endpoint
accessible to both runners.

The original-side runner feeds the pinned controller directly from test rows. The
Harbor side reconstructs the same request from generated tasks and passes the
answer through artifact collection and a separate verifier. Both paths use the
same original controller, HTTP transport, pinned worker image and restricted
scorer. A shared worker limits each Python block to 30 seconds and 64 KiB of
console output. It starts without network access or host mounts. Review these
execution differences from the published native harness with the team before
running parity. A keyless standard Terminus-2 smoke was attempted separately; one case produced a collected correct answer, one scored zero and one exceeded the CPU inference time limit. A subsequent independent-case matrix completed all six trials with no execution exceptions. Terminus-2 with Qwen3 4B (qwen3:4b-instruct-2507-q4_K_M) collected answers for 3/3 cases and scored 1/3 (case-1077 correct); Qwen2.5-Coder 1.5B collected no answer files and scored 0/3. The Qwen3 route alone passed the pre-existing smoke gate. These fixed cases are integration checks, not a representative accuracy benchmark or a substitute for any team-required Codex/Claude-Code experiment. See [r56 validation and all raw artifacts](https://github.com/mimosapudical/adapters/actions/runs/46754470646).

For a team-approved hosted endpoint, fill the plan, pull its digest-pinned image
with Docker, and provide the API key in the execution environment:

```bash
uv run python -m medcalc_bench_verified.run_paired --plan approved-plan.json --output /new/evidence-directory --pilot-only
```

The five-case pilot summary records that full parity is incomplete. The
[fork validation workflow](https://github.com/mimosapudical/adapters/blob/a65ea2e13ff8010a59e4f7dd5ed135d362ebca74/.github/workflows/medcalc-live-parity.yml)
provides the same entry point. Select `stage=pilot` for the first run, enter
the team-confirmed plan details, and store the key as
the `MEDCALC_API_KEY` repository Actions secret. Resume a completed stage by
dispatching the next stage on the same branch with `smoke_only` turned off and
the prior successful run ID and attempt number.

The driver follows the same paired order for every invocation. On a persistent
Linux Docker host, start with `--pilot-only`. After reviewing the pilot, run the
same command and output path with `--resume --through-run 1`, then advance
through runs 2 and 3. Completed stages are checked from their raw results and
reused. The driver checks the plan and adapter files before resuming and stops
on incomplete stages so their attempts can be inspected. It writes the full
mean, sample SEM and range-overlap summary after all three pairs are complete.
Use a persistent host for the full experiment if the pilot projects a longer
runtime than the hosted job allows.

The offline stub validates transport, Docker execution and grading. An exploratory
one-case local-model run exercised three matching requests per side and reached
its call cap on both sides. Both runs provide engineering evidence only.

Report original/Harbor raw run scores, mean ± sample SEM, per-calculator results,
errors, and the required overlap of run-score ranges. SEM = sample standard
deviation / sqrt(number of runs). Range overlap is the repository's acceptance
rule, not a formal proof of statistical equivalence. Retain raw traces and actual
API costs. See Notes & Caveats for current publication status.

## Notes & Caveats

**Sampling rationale.** The contributor reports that the initial maintainer guidance in Discord suggested 50 cases. We used 55 instead to cover every one of the 55 calculator types exactly once (each type has 20 test cases). This is a stratified, frozen sample, not a claim of separate approval for the expanded size.

**Credit and usage accounting.** The retained pilot and three paired runs contain 340 case attempts and 3,482 recorded API calls (3,395 formal; 87 pilot), all reporting model deepseek-v4-1-flash-261017. Provider-reported usage: 13,027,380 input tokens (11,820,800 cached, included in input), 2,501,392 output tokens; 15,528,772 total. The sponsor budget was USD 50; actual USD/credit debits are not available in the retained traces and may include earlier attempts. `parity_costs` remains null until the provider statement is confirmed. No new paid calls were made for final integration or publication.

**Publication status.** The official HF upload was rejected by the server file-count limit (1,367,622 files after push versus 1,000,000 allowed). All 19,643 files were preserved in a lossless contributor-hosted archive, uploaded and downloaded for SHA-256 verification in [publication CI](https://github.com/mimosapudical/adapters/actions/runs/46763287552). [Immutable evidence mirror](https://huggingface.co/datasets/Nikki11111111111111/medcalc-bench-verified-parity-evidence/tree/59c443b27de39f48377e0b7cc68095afc271afee); [official HF discussion/PR](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/338) (draft, alternate storage acceptance pending). Archive SHA-256: `b10af299d775f64068ec878f45db3275258e9a1fa68b7b6c124e937c83d5b7eb`. [Dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/332) is open; registry publication and post-publish validation remain pending.

Historical reference and parity evidence predates the review hardening of task
instructions, verifier error handling, and worker failure reporting. Native
controller inputs and valid-answer grading are intended to remain unchanged.
Regenerate the dataset and repeat keyless oracle, Nop, and integration checks
before claiming validation of the revised generated bytes. The prior strict
byte-equivalence script is historical and is not evidence of equivalence for
the revised templates.

Reference validation used Harbor Docker and a separate verifier on all 1,100
test cases. Oracle returned reward 1 on 1,100/1,100 and Nop returned reward 0 on
1,100/1,100, with zero exceptions among accepted trials. One initial shard
stopped before grading because its Docker daemon was unavailable. The final
aggregation replaced that shard with its infrastructure recovery and checked
distinct IDs and matching task checksums across controls.

Repeatability check: feeding the same pinned 1,100 reference answers into the
upstream grading function and the restricted scorer produced 1,100/1,100 on
both for each of five repeats, with no case-level changes. This check runs the
grade functions directly and makes no model calls. For the malformed text
`invalid`, the upstream grading function raises `NameError` for 1,040 numeric
cases and the score wrapper returns zero for the other 60 cases. Both paired
runners use the restricted scorer, which returns zero for that malformed text
on all 1,100 cases. An endpoint or infrastructure failure is recorded as a
failed run, rather than a graded answer.

- [Final reference evidence and raw trial artifacts](https://github.com/mimosapudical/adapters/actions/runs/44444712671)
- [Native transport and Docker smoke](https://github.com/mimosapudical/adapters/actions/runs/45017558842)
- [Exploratory local-model transport run](https://github.com/mimosapudical/adapters/actions/runs/45018712034)

The original oracle replays the released gold files. Numerical answer handling
uses restricted Python arithmetic for both sides of the proposed experiment.
The live comparison covers the resulting shared code execution configuration
and the selected subset. The standard CLI agent sees an output-file instruction
and is evaluated separately from the matched native-controller pair.

## Installation / Prerequisites

Python 3.12+, uv, Linux Docker Engine with Compose; access to pinned public GitHub
files during generation. No GPU or model key is needed for oracle validation.
`uv sync --locked` installs the pinned Harbor test runtime. Production adapter
logic itself uses only the Python standard library.

## Troubleshooting

- A digest failure means the input is not the pinned release; do not bypass it.
- A missing answer scores zero. A missing scorer/gold or container error is an
  infrastructure failure and must not be described as model failure.
- CI fails for missing trials, exceptions, incorrect rewards, or shared verification.
- Actual provider billing, registry publication and official acceptance of the alternate HF evidence location remain pending.

## Citation

MedCalc-Bench: Evaluating Large Language Models for Medical Calculations.
NeurIPS 2024 Datasets and Benchmarks. https://arxiv.org/abs/2406.12036

Harbor Adapters and Harbor-Index: Infrastructure and a Curated Meta-Dataset for
Large-Scale Agentic Evaluation. https://arxiv.org/abs/2609.04298

```bibtex
@inproceedings{khandekar2024medcalc,
  title = {MedCalc-Bench: Evaluating Large Language Models for Medical Calculations},
  author = {Khandekar, Nikhil and others},
  booktitle = {Advances in Neural Information Processing Systems},
  year = {2024},
  url = {https://arxiv.org/abs/2406.12036}
}
```

Runtime: https://github.com/harbor-framework/harbor/tree/99218a4611e3bd76e49ce3b5f977e8c8134ad3ac

## Authors & Contributions

Original benchmark and dataset: MedCalc-Bench / Verified contributors.
Adapter implementation and validation: Jingzhi Chen, with Codex assistance.
