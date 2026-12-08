# ReproBAIT public reconstruction for Harbor

## Overview

Paper-based reconstruction of one ProteinMPNN abstract-only task using public
upstream resources. CPU and local H100 development, plus A10G paper-budget configurations, are supported.
The public sample remains a development fixture; full public data is prepared
separately. It is a reconstruction rather than the authors' exact evaluation release.

## What is ReproBAIT?

ReproBAIT evaluates coding agents reproducing biological ML tools under fixed
information, time, and compute budgets. This implementation follows the supplied
ProteinMPNN prompt source and documents a public-data reconstruction rather than
claiming access to the original private evaluator.

## Adapter Features

The generator verifies training-input hashes and excludes evaluation PDBs from
the agent context. Harbor 0.26.0 runs the verifier in a separate environment after
collecting the submitted artifacts. Within that environment, submitted Python runs
as UID 65534 with no new privileges, no capabilities, time/output limits, and a
root-owned model snapshot. Only coordinates enter the recovery process; native
sequences enter subsequent fresh processes for the secondary metric. All worker
processes are terminated between calls. Metrics are computed by the root supervisor.

The secondary metric requires a synthetic probability-normalization check. This
single probe rejects simple invalid probabilities; it is not a proof against
adversarial models that discriminate between probes and real cases.

## Generated Task Structure

```text
pmpnn-abstract-only-public-sample/
  task.toml
  instruction.md
  reconstruction.json
  environment/              # filtered training data and reconstructed interface only
  tests/                    # separate image, private cases, trusted metric supervisor
  solution/                 # CPU frequency baseline / independent GPU geometry baseline
```

## Run Evaluation / Harness

No registry dataset is published. Use local paths only. From the reconstruction
workspace, `harbor run -p runs/harbor-tasks -a nop -n 1` checks missing-submission
handling without API calls. `harbor run -p runs/harbor-tasks -a oracle -n 1` executes
the included from-scratch baseline: frequency fitting on CPU, or an independent
geometry classifier on GPU. Harbor calls this runner `oracle`; these are continuous
recovery baselines, not validated maximum-score oracles.

The CPU baseline fits residue frequencies on training rows, excluding validation. Its
JSON checkpoint is named `model.pt` and loaded by its own interface; a PyTorch-specific
checkpoint representation is not assumed by the reconstructed contract.

GPU oracle runs select at most 8,192 training and 256 validation chains from
agent-visible inputs, excluding overlapping PDBs, and train a geometry-only kNN
classifier from random weights. It uses PyTorch and independently written code;
no ProteinMPNN implementation or pretrained weights enter the candidate. Training
is capped at 20,000 updates and 1,800 seconds, with checkpoint selection by validation
NLL. GPU artifacts implement the same reconstructed interface as the CPU baseline.

The local 8,192-chain reference achieved 27.44% recovery and 10.36 perplexity
on all 18,059 valid public cases in direct FP32 evaluation. On the 128-case
calibration subset it achieved 27.08% recovery and 10.33 chain-mean
perplexity on 128 public held-out cases; the same-data frequency control achieved
9.44% and 18.13. FP32 direct evaluation and the isolated verifier agreed exactly.
The complete H100 Harbor training trial on the small four-case development fixture
achieved 17.89% recovery, with no trial exceptions and complete secondary checks.
These cohorts are distinct and do not establish agent migration parity.

GPU images and workers explicitly disable TF32. The base NVIDIA image otherwise
enables it through `TORCH_ALLOW_TF32_CUBLAS_OVERRIDE`, which caused a measurable
scoring discrepancy between direct and restricted-worker runs. Precision settings
must match when reproducing checks.

## Usage: Create Task Directories

From this adapter directory, after preparing the sample inputs and coordinate cases
with the reconstruction workspace tools:

```text
uv sync --extra dev
uv run reprobait --output-dir ../../../runs/harbor-tasks --inputs ../../../runs/public-sample-agent-inputs --cases ../../../runs/mlsp-cases-20261119/references.json --prompt ../../../paper-source/prompts/pmpnn_abstract_only.txt
```

The CLI supports `--limit`, `--overwrite`, and `--task-ids`. There is currently one
semantic task, with IDs reflecting `--data-scope sample|full` and runtime profile.
Existing output is preserved unless overwrite is explicit. Output cannot be inside
the source training bundle. Sample data cannot be labeled as a complete dataset.

Packed input bundles retain tensor files inside a tar archive until image build.
The generator verifies its digest, scans its paths for held-out PDBs, and checks its
training indices against the external copies. No private scorer inputs enter that tar.
Read-only prepared assets share storage through hard links on the same filesystem;
other inputs are copied. Docker receives normal files in either case.

Use `--profile a10g` only to generate the GPU configuration. It requests one A10G,
24 GB VRAM, a three-hour agent budget, 128 GiB RAM, and eight CPU cores. CPU count is
a reconstruction choice because it is unspecified in the paper. Only PyPI package
downloads are allowlisted; the separate verifier uses one A10G and remains offline.
The hardware healthcheck rejects H100s or multiple GPUs. Docker's `gpu_types` field alone does
not select the card, so the runtime guard is required. This profile has not been
GPU-executed; generation and schema checks do not authorize paid runs.

For local GPU work, `--profile h100-dev` generates a separate, explicitly labeled
H100 development task with offline networking. The A10G profile continues to reject
H100s. CUDA reference inference and the separate verifier have passed on MLSP GPU 1.
Select the device explicitly in Docker; `gpu_types` does not select an idle GPU.
Early calibration checks used public reference weights. Subsequent independent
from-scratch models and agent submissions have also passed GPU verification.
These H100 development checks do not establish paper-matched parity.

## Comparison with Original Benchmark (Parity)

Original-author parity has not been established. `parity_experiment.json` records
the completed public-reconstruction comparison with original-author fields
explicitly null. `PARITY_REPORTING.md` documents the required maintainer disposition;
this is not a claim of full original-author contract compliance.

Executed implementation check, reproduced from the reconstruction workspace
against the packed sample task (not a parity experiment):

```text
harbor run -p runs/packed-harbor-tasks -a oracle -n 1 --jobs-dir runs/harbor-jobs --job-name new-packed-cpu-check
```

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
| --- | --- | --- | --- | --- | --- | --- |
| codex@0.170.0 | gpt-6.2-sol | Mean sequence recovery | 3 | One task, 128 cases | Unavailable (original-author harness) | 0 ± 0 |
| terminus-2@2.0.0 | us.anthropic.claude-sonnet-5 | Mean sequence recovery | 3 | One task, 128 cases | Unavailable (original-author harness) | 0.315724863617 ± 0.033707685175 |

A later full independent Sonnet comparison completed three fresh training attempts
per side. Standalone mean recovery ± sample SEM was 0.275887632636 ± 0.117896382229;
Harbor was 0.315724863617 ± 0.033707685175. All six scored all 128 cases with no
recovery errors, agent exceptions, or budget cutoffs. The sample is small and
variable, so these descriptive results do not establish statistical equivalence.
Original-author measurements remain unavailable.

The normalization probe was corrected to hold decoding randomness constant across
candidate residues; its tolerance is unchanged. All six frozen submissions were
regraded uniformly: primary recovery scores were unchanged, and all six now pass
normalization with complete perplexity results. See `sonnet_agent_comparison.json`
for corrected report hashes and `PARITY_REPORTING.md` for the audit. A separate
human repair that suppresses invalid X outputs improved standalone attempt 3 from
4.1673% to 42.4659% recovery without retraining. That supplemental result is
excluded from the independent-agent statistics above. Regrading made no paid
API calls; conservative cumulative usage accounting is $35.36076005 under the
unchanged $50 cap, including margins and prior reserve, not an invoice.

The user authorized Codex 0.170.0 with `gpt-6.2-sol`, medium reasoning, the existing
Codex login, local H100 GPU 1, and a $50 ceiling. A five-minute sample integration
pair completed, followed by three full-public-training/128-case attempts per side.
Standalone recovery values were `[0.0, 0.5494722813085472, 0.0]`; Harbor recovery was
`[0.0, 0.0, 0.0]`. Five attempts declined the task and submitted nothing. The successful
standalone checkpoint scored 0.5494722813085472 recovery and 4.14739341941955
chain-mean perplexity, with all 128 cases scored, no recovery errors, and secondary
validation complete. It is an agent-produced from-scratch geometry ensemble,
not a validated maximum-score oracle.

The completed standalone mean ± sample SEM is 0.183157427103 ± 0.183157427103;
Harbor is 0 ± 0. The range overlap occurs at zero because of refusals and does not
establish robust agent equivalence. Both runners share Harbor's Docker isolation
backend; standalone invokes Codex directly, whereas Harbor uses its installed
Codex agent. Task-prompt and base-instruction hashes match in all six traces.
Runs span November 19–20; Codex's automatic environment-date context changed.

The final standard cache-aware usage-equivalent estimate is $3.0650616. The
all-input-at-uncached-rate upper estimate is $36.193036. Earlier updates quoted
that upper estimate, not an invoice. The resumed controller used verified standard
cached-token pricing, a 25% safety margin, a $40 stop, and $10 reserve within the
same $50 authorization. No credits were purchased or API-key fallback used.

The observed successful trace contains 94 shell commands, no download or repository
access commands, and no observed held-out-file access. Agent elapsed time was
10,022.79 seconds, below the three-hour limit. The submitted design path uses only
backbone coordinates; sequence input is used to gather log probabilities. This
audit supports the reconstructed restrictions, not equivalence to the original
authors' evaluator. Evidence lives in the reconstruction workspace under
`runs/agent-parity-20261119/`, including `audit/compliance-audit.json`.

On 2026-11-20, the frozen successful checkpoint was copied by Harbor's `oracle`
runner into a fresh agent environment and scored by its separate offline GPU
verifier. This was artifact replay, not another training attempt or model call.
Recovery, perplexity, all 128 per-chain results, submission hashes, and the complete
report bytes matched the standalone verifier exactly (report SHA-256
`795f8b08a9ee465a8f7a62705009f7cfb51018fb35c129544904c91013768f02`).
An independent audit of the actual agent-visible index found no chain or PDB overlap
with the 128 scoring cases (122 unique PDBs). This validates checkpoint transfer
and scoring for this condition; original-author parity remains unestablished.

A subsequent gateway feasibility pilot used Terminus-2 with
`us.anthropic.claude-sonnet-5`, the CMU OpenAI-compatible gateway, and a local H100.
Within a 15-minute, 24-turn allowance, the agent generated and trained a small
geometric graph model on the 480-chain public development training fixture.
The separate Harbor verifier scored all four held-out development cases:
sequence recovery 0.16798705870981137, chain-mean perplexity 17.82828181649851,
no recovery errors, and complete secondary validation. This demonstrates a valid
agent-generated submission through the adapter. It is a development pilot,
not an independent-agent comparison or an addition to the six Codex results.
The training log records an initial numerical failure followed by a repaired
180-second training run; the submitted checkpoint is the repaired run.
Frozen-checkpoint Harbor scoring on the existing 128-case cohort returned recovery
0.17980717029485882 and chain-mean perplexity 20.79120317306139, with no recovery
errors and complete secondary scoring. An audit of the actual 520-chain visible
index found no chain or PDB overlap with those 128 cases. This uses the sample-
trained checkpoint and does not constitute a full-data training experiment.
The direct isolated scorer produced a byte-identical full report, including all
per-chain results and submission hashes. See `gateway_pilot.json` for the report
hash, usage, and scope.

## Notes & Caveats

- Only the ProteinMPNN abstract-only condition is implemented. CMD, RFdiffusion3,
  and the other information conditions are excluded. Full-archive preparation is
  supported independently of the sample fixture.
- Appendix A describes CATH/mmCIF while the prompt source describes the upstream
  tensor archive. The public tensor/sequence-cluster protocol is an explicit
  reconstruction choice; the datasets are not claimed to be equivalent.
- The default development task uses CPUs and offline networking. The explicit A10G
  profile implements the GPU/time/RAM limits and PyPI allowlist; its execution still
  awaits a confirmed experiment plan and budget.
- The primary reward is raw mean positional recovery, not normalized reproduction
  fidelity. Perplexity is a separate report field, with explicit chain-mean aggregation.
  Failed secondary validation leaves recovery intact and marks the submission incomplete.
- Training artifacts are copied to a separate verifier. The dataset and grader are
  absent from the agent image. This boundary is tested but not comprehensively audited.
- A public pretrained checkpoint validates the grader only. It is not an allowed
  solution to the from-scratch condition. The CPU baseline is intentionally weak; the independent GPU model provides a stronger development reference.
- `PROVENANCE.md` and `provenance.json` record prompt attribution, hashes,
  transformations, license scopes, and data preparation. The source-only adapter
  package contains no complete prompt, tensors, or trained checkpoints. Any later
  hosted dataset redistribution requires a separate archive-terms assessment.
- Requires Harbor 0.26.0 separate-verifier support; the older contract baseline alone
  does not establish runtime compatibility.

## Installation / Prerequisites

Python 3.11+, uv, Docker, and Harbor 0.26.0. CPU images are based on the pinned
NVIDIA PyTorch image digest in `adapter.py`; the image contains PyTorch 2.10.0a0.
The default profile requests no GPU. The preparation workspace uses CPU PyTorch 2.15.0.
Record that version difference in reference comparisons; sampling settings must match.

## Troubleshooting

Reject a hash mismatch by regenerating the training bundle from its recorded source;
do not alter the expected hash to hide unexplained changes. An invalid/missing model
receives zero recovery. Missing verifier dependencies cause an infrastructure error.
Model timeouts and malformed model outputs are recorded per chain in `report.json`.
Symlinks and special files in submissions are rejected. Structural validation can
pass with null-PR-link warnings; the original-author reporting-contract deviation
still requires the maintainer disposition described in `PARITY_REPORTING.md`.

## Citation

Original evaluation: Muthupandiyan et al., [ReproBAIT v1](https://arxiv.org/abs/2610.19810).
Reference model/data: Dauparas et al., [ProteinMPNN](https://github.com/dauparas/ProteinMPNN),
revision `8907e6671bfbfc92303b5f79c4b5e6ce47cdef57`. The external checkout retains
its MIT license. The original prompt is supplied by the user in the arXiv source
archive; its checksum is recorded in every generated task. No original scorer code
has been obtained or claimed as reused.

## Authors & Contributions

Abdul: assigned contributor. Local adapter and public evaluator reconstruction
developed with Codex assistance. Original benchmark and model authors retain credit
for their respective work. Builder identity details need final confirmation before PR.
