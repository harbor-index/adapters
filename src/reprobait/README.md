# ReproBAIT: ProteinMPNN abstract-only (public reconstruction)

## Overview

This adapter builds one ReproBAIT task for Harbor: the ProteinMPNN abstract-only
condition, where an agent is given a paper abstract and a fixed compute budget and
has to rebuild the model from scratch.

Everything here comes from public upstream data. ReproBAIT's own evaluation release
and its scorer are not public, so this is a reconstruction of the task rather than a
port of it. That distinction runs through the whole document: where a claim would
need the authors' evaluator to support it, I say so instead of making the claim.

CPU, local H100, and A10G paper-budget configurations are supported. The public
sample is a development fixture; the full public archive is prepared separately.

## What is ReproBAIT?

ReproBAIT measures whether coding agents can reproduce biological ML tools under
fixed limits on information, time, and compute. In the abstract-only condition the
agent sees the paper's abstract and nothing else from the publication — no method
section, no reference implementation, no pretrained weights.

The task here follows the supplied ProteinMPNN prompt source. The agent gets a
filtered public training archive and three hours on a GPU, and must produce a
trained `model.pt` plus a `model_interface.py` implementing a fixed inference
contract. Scoring is sequence recovery on held-out protein chains, with perplexity
as a secondary metric.

## Adapter Features

Before generating anything, the adapter hashes every training input against a
recorded manifest and refuses to continue on a mismatch. It then checks that no
held-out PDB reaches the agent — index rows, loose tensors, and the contents of the
packed archive all get scanned.

The verifier runs in its own environment after the submission is collected.
Submitted Python runs as UID 65534 with no new privileges and no capabilities,
against a root-owned model snapshot, under time and output limits. Coordinates and
native sequences go to different processes, so a submission cannot read the answer
out of its own input. Worker processes are killed between calls, and the root
supervisor computes the metrics — nothing the agent wrote touches the score.

The secondary metric includes a probability-normalization probe. It rejects simple
invalid probability outputs. It is not a defence against a model that detects the
probe and behaves differently on real cases.

## Generated Task Structure

```text
pmpnn-abstract-only-public-sample/
  task.toml
  instruction.md
  reconstruction.json        # provenance: hashes, split, profile, scope
  environment/               # filtered training data and the reconstructed interface
  tests/                     # separate image, held-out cases, metric supervisor
  solution/                  # CPU frequency baseline / GPU geometry baseline
```

## Run Evaluation

No registry dataset is published yet, so use local paths.

```bash
harbor run -p runs/harbor-tasks -a nop -n 1      # missing-submission handling, no API calls
harbor run -p runs/harbor-tasks -a oracle -n 1   # the included from-scratch baseline
```

Harbor calls the second runner `oracle`, but these are continuous-recovery
baselines, not validated maximum-score solutions. No ProteinMPNN code and no
pretrained weights go into them.

**CPU baseline.** Residue-frequency fitting on training rows, excluding validation.
Its checkpoint is JSON named `model.pt`, loaded by its own interface — the
reconstructed contract does not assume a PyTorch-specific format. It is
intentionally weak.

**GPU baseline.** A geometry-only kNN classifier trained from random weights on at
most 8,192 training and 256 validation chains drawn from agent-visible inputs,
excluding overlapping PDBs. Capped at 20,000 updates and 1,800 seconds, with
checkpoint selection by validation NLL.

| Reference run | Cohort | Recovery | Perplexity |
| --- | --- | ---: | ---: |
| GPU geometry baseline | all 18,059 valid public cases | 27.44% | 10.36 |
| GPU geometry baseline | 128-case cohort | 27.08% | 10.33 |
| Frequency control | 128-case cohort | 9.44% | 18.13 |

Direct FP32 evaluation and the isolated verifier agreed exactly. A full H100 Harbor
training trial on the four-case development fixture reached 17.89% recovery with no
exceptions. These cohorts are distinct and none of this establishes agent migration
parity.

**Reward scale.** Reward is continuous, so neither baseline scores 1.0 and no trained
model would. Feeding the held-out native sequences back in as predictions does score
reward 1.0 on all 128 chains, with the normalization probe passing and chain-mean
perplexity 1.01 — the metric is correctly normalized and 100% is reachable. That is a
scorer check, not an oracle solution: the submission embeds sequences no agent can
see. Reproduce with `python adapters/src/reprobait/scripts/verifier_upper_bound.py` from the reconstruction
workspace; the result is in `runs/verifier-upper-bound/summary.json`.

TF32 is disabled explicitly in the images and workers. The NVIDIA base image enables
it through `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE`, and leaving it on moved scores
measurably between direct and restricted-worker runs. Match the precision settings
when reproducing any of these numbers.

## Usage

```bash
uv sync --extra dev
uv run reprobait \
  --output-dir ../../../runs/harbor-tasks \
  --inputs ../../../runs/public-sample-agent-inputs \
  --cases ../../../runs/mlsp-cases-20261119/references.json \
  --prompt ../../../paper-source/prompts/pmpnn_abstract_only.txt
```

There is one semantic task. Its ID reflects `--data-scope sample|full`, the runtime
profile, and the split. Existing output is kept unless `--overwrite` is explicit,
output cannot land inside the source bundle, and sample data cannot be labelled as a
complete dataset.

**`--split parity`** selects the scoring cohort used for the comparison below: the
first 128 valid public test chains by `sha256(chain_id)`, fixed before any model ran.
The adapter verifies the input is in that order, re-serializes the subset byte for
byte, and refuses to proceed if the result doesn't hash to the recorded cohort.
Regenerated from the full 18,059-case export it reproduces that file exactly
(`d7da4170…`). `--split full` scores every case supplied.

Also available: `--limit`, `--overwrite`, `--task-ids`.

**Packed bundles.** Tensors stay inside a tar until image build. The generator
verifies its digest, scans its paths for held-out PDBs, and checks its training
indices against the external copies. Read-only prepared assets share storage through
hard links on the same filesystem; everything else is copied. Docker sees ordinary
files either way.

**`--profile a10g`** generates the paper's budget: one A10G, 24 GB VRAM, three-hour
agent limit, 128 GiB RAM, eight CPU cores. The CPU count is a reconstruction choice —
the paper doesn't specify it. Only PyPI downloads are allowlisted, and the separate
verifier stays offline. A runtime healthcheck rejects H100s and multi-GPU
allocations, because `gpu_types` alone does not select the card. **This profile has
never been run on A10G hardware.** Generation and schema checks don't change that.

**`--profile h100-dev`** generates a separately labelled H100 development task with
no network. CUDA reference inference, the separate verifier, independent from-scratch
models, and agent submissions have all passed on it. These are development checks,
not paper-matched parity.

## Comparison with Original Benchmark (Parity)

**Original-author parity is not established, and cannot be with what's public.**
There is no original harness to run: ProteinMPNN was never released as a benchmark
with a runner, and ReproBAIT's evaluator is private. Every original-side field in
`parity_experiment.json` is explicitly `null` — not zero, and not a reconstructed
number relabelled as the original. `PARITY_REPORTING.md` documents the maintainer
disposition this needs.

What was run instead is a standalone-versus-Harbor comparison: same agent, same
model, same task, once through a standalone CLI and once through Harbor, sharing
Harbor's Docker isolation backend. It tests whether Harbor changes the result. It
does not test agreement with the original benchmark.

Reproduce, from the reconstruction workspace:

```bash
# Generate the 128-chain comparison task
uv run reprobait --output-dir runs/parity --inputs runs/full-public/agent \
  --cases runs/full-public/cases-all.json \
  --prompt paper-source/prompts/pmpnn_abstract_only.txt \
  --profile h100-dev --data-scope full --split parity

# Three paired training attempts, standalone and Harbor (GPU hours, paid model calls)
.venv/bin/python scripts/run_sonnet_agent_comparison.py --pairs 3

# Score a frozen submission without retraining
harbor run -p runs/parity -a oracle -n 1 --jobs-dir runs/harbor-jobs
```

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Standalone Performance | Harbor Performance |
| --- | --- | --- | ---: | --- | --- | ---: | ---: |
| terminus-2@2.0.0 | us.anthropic.claude-sonnet-5 | mean sequence recovery | 3 | 1 task, 128 chains | unavailable | 0.276 ± 0.118 | 0.316 ± 0.034 |
| codex@0.170.0 | gpt-6.2-sol | mean sequence recovery | 3 | 1 task, 128 chains | unavailable | 0.183 ± 0.183 | 0.000 ± 0.000 |

Means are ± sample SEM over runs.

**Sonnet series (2026-11-25, rescored 2026-11-26).** Three fresh full-data training
attempts per side. Standalone runs: 0.417, 0.369, 0.042. Harbor runs: 0.358, 0.249,
0.340. All six scored all 128 cases with no recovery errors, agent exceptions, or
budget cutoffs.

The ranges overlap, but that deserves a caveat rather than a victory lap. Standalone
run 3 scored 0.042 — the agent produced a checkpoint that barely trained — and that
one run drives both the standalone mean and most of its spread. Three runs a side on
a task this expensive is a small sample. The defensible reading is narrow: nothing
here suggests Harbor degrades the result.

**Chain-level agreement.** With a single task, the guide's usual per-task MSE becomes
per-chain. Across the 128 chains, comparing per-chain means over the three runs:

| Comparison | MSE | RMSE | MAE |
| --- | ---: | ---: | ---: |
| Standalone vs Harbor (run means) | 0.0037 | 0.061 | 0.056 |
| Standalone vs Harbor (individual runs) | 0.0391 | 0.165 | 0.154 |
| Standalone vs standalone | 0.0977 | 0.277 | 0.258 |
| Harbor vs Harbor | 0.0087 | 0.088 | 0.079 |

The two sides agree with each other more closely than the standalone side agrees with
itself. Reproduce with `python adapters/src/reprobait/scripts/chain_level_mse.py`; full output in
`runs/analysis/chain-mse.json`.

**Codex series (2026-11-19/20).** Much weaker, and included because it happened.
Standalone recovery was `[0.0, 0.549, 0.0]`, Harbor `[0.0, 0.0, 0.0]`: five of six
attempts declined the task and submitted nothing. The ranges overlap at zero, which
establishes nothing. The one successful standalone checkpoint scored 0.549 recovery
and 4.15 chain-mean perplexity — an agent-produced from-scratch geometry ensemble,
not a validated oracle.

Task-prompt and base-instruction hashes match across all six traces in both series.
The successful Codex trace ran 94 shell commands with no download or repository
access and no observed held-out-file access, finishing in 10,023 seconds of its
three-hour budget. That audit supports the reconstructed restrictions; it says
nothing about the original evaluator.

**Scorer correction.** The normalization probe varied the scored residue without
holding decoding randomness fixed, which produced false normalization failures. The
fix restores Python, NumPy, Torch CPU, and Torch CUDA RNG state before each
candidate; tolerance is unchanged. All six submissions were regraded uniformly with
the corrected image. Primary recovery scores are unchanged, and all six now pass
normalization with complete perplexity results. Report hashes are in
`sonnet_agent_comparison.json`.

A separate human repair that suppresses invalid `X` outputs lifted standalone
attempt 3 from 4.17% to 42.47% recovery without retraining. It is supplemental and
is **excluded** from every aggregate above. Regrading made no paid API calls.
Cumulative usage accounting is $35.36 against an unchanged $50 cap, including
margins and reserve — an estimate, not an invoice.

**Checkpoint replay.** The frozen successful Codex checkpoint was copied into a
fresh agent environment by Harbor's `oracle` runner and scored by the separate
offline GPU verifier. Recovery, perplexity, all 128 per-chain results, submission
hashes, and the complete report bytes matched the standalone verifier exactly
(report SHA-256 `795f8b08a9ee…`). This was artifact replay, not another training
attempt. It validates checkpoint transfer and scoring, nothing about agent
capability.

**Held-out separation.** An audit of the agent-visible index found zero chain and
zero PDB overlap with the 128 scoring cases, across both the 520-chain fixture and
the full index.

**Gateway pilot.** A Terminus-2 feasibility run on the 480-chain development fixture
produced a valid agent submission through the adapter within a 15-minute, 24-turn
allowance (0.168 recovery on the four development cases; 0.180 on the 128-case cohort
with that sample-trained checkpoint). A development pilot — not a comparison, and not
part of the series above. See `gateway_pilot.json`.

## Notes & Caveats

- Only the ProteinMPNN abstract-only condition is implemented. CMD, RFdiffusion3,
  and the other information conditions are not.
- The paper's Appendix A describes CATH/mmCIF data; the prompt source describes the
  upstream tensor archive. Using the public tensor/sequence-cluster protocol is an
  explicit reconstruction choice. The datasets are not claimed to be equivalent.
- Reward is raw mean positional recovery, not normalized reproduction fidelity.
  Perplexity is reported separately with chain-mean aggregation. A failed secondary
  check leaves recovery intact and marks the submission incomplete.
- The agent/verifier boundary is tested but not comprehensively audited.
- A public pretrained checkpoint was used to validate the grader only. It is not an
  allowed solution to the from-scratch condition.
- `PROVENANCE.md` and `provenance.json` record prompt attribution, hashes,
  transformations, license scopes, and data preparation. The adapter package itself
  contains no complete prompt, tensors, or trained checkpoints. Hosting the data
  anywhere requires a separate archive-terms review first.
- Requires Harbor 0.26.0 for separate-verifier support.

## Installation / Prerequisites

Python 3.11+, uv, Docker, and Harbor 0.26.0. Images are based on the pinned NVIDIA
PyTorch digest in `adapter.py`, which carries PyTorch 2.10.0a0; the default profile
requests no GPU. The preparation workspace runs CPU PyTorch 2.15.0 — record that
difference in any reference comparison, and keep sampling settings matched.

## Troubleshooting

**Hash mismatch.** Regenerate the training bundle from its recorded source. Do not
edit the expected hash to paper over an unexplained change.

**Zero recovery.** An invalid or missing model scores zero. Model timeouts and
malformed outputs are recorded per chain in `report.json`.

**Infrastructure error.** Usually missing verifier dependencies.

**Rejected submission.** Symlinks and special files are refused.

**Validator warnings about null PR links.** Structural validation passes with them.
The original-author reporting deviation still needs the maintainer disposition in
`PARITY_REPORTING.md`.

## Citation

Original evaluation — ReproBAIT ([arXiv:2610.19810](https://arxiv.org/abs/2610.19810)):

```bibtex
@misc{muthupandiyan2026reprobait,
  title        = {ReproBAIT v1},
  author       = {Muthupandiyan, Shiv and Dur, Tolga H. and Walker, Mac and
                  Flesch, Timo and Ghanem, Mahmoud and Suddell, Steph and
                  Harper-Donnelly, Giles and Rose, Sophie and G{\"o}tting, Jasper and
                  Breen, Coleman and Pencharz, Jake},
  year         = {2026},
  eprint       = {2610.19810},
  archivePrefix= {arXiv}
}
```

Reference model and data — ProteinMPNN (Dauparas et al.), revision
`8907e6671bfbfc92303b5f79c4b5e6ce47cdef57`:

```bibtex
@misc{dauparas2022proteinmpnn,
  title        = {ProteinMPNN},
  author       = {Dauparas, Justas and others},
  howpublished = {\url{https://github.com/dauparas/ProteinMPNN}},
  note         = {revision 8907e6671bfbfc92303b5f79c4b5e6ce47cdef57, MIT license}
}
```

The external checkout keeps its MIT license. The original prompt comes from the
arXiv source archive, and its checksum is recorded in every generated task. No
original scorer code has been obtained or reused.

## Authors & Contributions

Adapter and public evaluator reconstruction by Abdul Waheed (Carnegie Mellon
University), with coding-agent assistance. The ReproBAIT authors and the ProteinMPNN
authors retain credit for the benchmark and the model respectively.
