# Pyrite Adapter

## Overview

Harbor adapter for Pyrite, a pairwise protein-ligand pose-ranking benchmark
from Genesis Therapeutics. Each task presents two docked poses (A and B) of
the same protein-ligand complex; the agent must pick the pose closer to the
experimental binding mode and write the single letter `A` or `B` to
`/workspace/answer.txt`. The adapter converts both upstream sets
(curated 750 + random 750 = 1,500 tasks).

- Upstream repo: https://github.com/genesistherapeutics/pyrite
  (pinned commit `013d5655a8b19fde7184859f8ee047aad175420a`)
- Paper: https://arxiv.org/abs/2611.14511
- Dataset: https://huggingface.co/datasets/genesisml/pyrite
- License: CC BY 4.0 (Copyright 2026 Genesis Therapeutics)

## What is Pyrite?

Pyrite is a pairwise pose-ranking benchmark. Each item is a pair of docked
poses of the same protein-ligand complex from public RCSB PDB entries, and
the ground-truth label is the pose closer to the crystallographic binding
mode. It ships as two 750-pair sets with the same 113-column schema:
**curated** (harder, hand-selected pairs) and **random** (randomly sampled
pairs). Each pair is annotated with a temporal split
(`released_after_af3_cutoff`, pre/post AlphaFold3 training cutoff) and a
difficulty label (`pair_kind`: `good_bad` vs `good_maybe`). Upstream scoring
is mean per-structure accuracy. Reported best-agent scores are 67-74%.

## Adapter Features

- Converts all 1,500 pairs (curated + random) into Harbor tasks; the set is
  recorded in task metadata and in the task name
  (`pyrite-curated-pair-02755`, `pyrite-random-pair-01512`, ...).
- One fixed, adapter-authored prompt (upstream ships data only: no prompt,
  no eval harness). The identical prompt is used on both parity sides.
  Prompt contents: ligand SMILES, water/ion context, pair-comparison
  metrics, per-pose interaction fingerprints, pose-intrinsic descriptors
  (MM-GBSA, PoseBusters, Mogul, torsion strain, shape), and the full 3D
  ligand coordinates for both poses. Median prompt length is about 5.7k
  characters (~1,400 tokens) after leakage stripping (below).
- Label-leakage exclusion: columns computed against the crystal structure
  (RMSD to crystal, lDDT-PLI, ground-truth interaction overlap,
  electron-density fractions, `correct`, `MM_correct`) are never rendered.
  Identifiers that would allow looking up the crystal structure (PDB id,
  structure id, pair id, UniProt accession/name) are also excluded from
  the instruction. The upstream `pose_A`/`pose_B` text itself embeds a
  `quality/analysis:` line with crystal-derived metrics (RMSD to crystal,
  lDDT-PLI, ground-truth interaction overlap); the adapter strips that
  line from every pose — without this, the label is readable directly
  from the instruction.
- Upstream A/B presentation order is kept: labels are balanced
  (A correct in 739/1,500 tasks, B in 761/1,500).
- Separate verifier environment: only `/workspace/answer.txt` crosses the
  agent-to-verifier boundary (`artifacts` + `environment_mode = "separate"`).
  The reward is written only by the verifier; there is no pre-written reward.
- Pinned upstream data: both CSVs are downloaded from the pinned commit and
  verified against recorded SHA-256 checksums at generation time.
- Pre-registered parity cohort: 150 tasks stratified by
  set x AF3 split x pair_kind (seed 20261226, `parity/parity_cohort.json`),
  reproducible with `--split parity`.
- Single-call agent scenario: the parity "original side" is
  `parity/run_original.py`, which sends the identical prompt to a model
  through an OpenAI-compatible endpoint.

## Generated Task Structure

```
pyrite-curated-pair-02755/
├── task.toml            # name = genesis-therapeutics/pyrite-curated-pair-02755
├── instruction.md       # the fixed prompt (poses, descriptors, coordinates)
├── environment/
│   └── Dockerfile       # python:3.11-slim, /workspace
├── solution/
│   └── solve.sh         # oracle: writes the correct letter
└── tests/
    ├── Dockerfile       # separate verifier image
    ├── test.sh          # runs verify.py
    ├── verify.py        # exact-letter check, writes /logs/verifier/reward.txt
    └── ground_truth.json
```

## Run Evaluation / Harness

```bash
# Oracle verification (default agent in run_pyrite.yaml)
harbor run -c src/pyrite/run_pyrite.yaml -p datasets/pyrite
```

After registry publication, the primary run method is
`harbor run -d genesis-therapeutics/pyrite`.

## Usage: Create Task Directories

```bash
cd src/pyrite
uv sync
# Full dataset (1,500 tasks). Downloads the two pinned upstream CSVs and
# verifies their SHA-256 checksums; or pass --data-dir <dir> for local copies.
uv run pyrite --output-dir datasets/pyrite --overwrite

# Pre-registered parity cohort only (150 tasks)
uv run pyrite --split parity --output-dir datasets/pyrite-parity --overwrite

# Single set / subset / debugging
uv run pyrite --split curated --output-dir datasets/pyrite-curated
uv run pyrite --task-ids pyrite-curated-pair-02755 --output-dir /tmp/one
uv run pyrite --limit 10 --output-dir /tmp/ten
```

## Comparison with Original Benchmark (Parity)

Upstream has no prompt or eval harness, so parity is defined against the
adapter-authored fixed prompt executed two ways: (1) original side =
`parity/run_original.py` (single model call per task, identical prompt,
system prompt, temperature, and max tokens), (2) Harbor side = the same
single-call configuration against the generated tasks. This protocol needs
maintainer confirmation; it is not a comparison against published upstream
scores, and no parity results are claimed yet.

Pre-registered plan: 150-task stratified cohort
(`parity/parity_cohort.json`, seed 20261226), 3 runs per side, DeepSeek 4.1
Flash (exact model ID to confirm with the team), metric = mean
per-structure accuracy (upstream convention) plus raw accuracy, reported as
mean ± sample SEM; sides match iff run-score ranges overlap. Failed API
calls are retried and, if still failing, excluded from the denominator and
recorded in an attempt ledger — never scored as wrong answers. Unparseable
replies are scored wrong and ledgered separately.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| single-call-llm@1 | DeepSeek 4.1 Flash (exact ID TBD) | mean per-structure accuracy | 3 | 150 (10%) | pending | pending |

Reproduction (original side; Harbor side uses the same cohort via
`--split parity`):

```bash
cd src/pyrite
export OPENAI_API_KEY=<team-provisioned parity key>
python parity/run_original.py --model <exact-model-id> --runs 3 \
  --out parity_original_results.json --ledger parity_attempt_ledger.jsonl
# Dry-run without keys (mock stub):
python parity/run_original.py --mock --runs 3
```

Links: original repo https://github.com/genesistherapeutics/pyrite;
adapter PR, dataset PR, and Hugging Face parity PR links to be added when
filed. `parity_experiment.json` will be created once parity runs exist; it
is intentionally absent before then (no placeholder results).

## Notes & Caveats

- **Adapter-authored prompt.** Upstream releases data and a viewer only.
  The prompt, answer format, and single-call parity protocol are new and
  need maintainer acceptance; parity therefore shows Harbor-vs-script
  equivalence of the same prompt, not equivalence to a published harness.
- **Both sets adapted.** Curated (750) and random (750) are both converted
  to reach the claimed 1,500 tasks, with set as metadata/stratum. Whether
  both sets count for Harbor Index 2.0, or only curated, is a maintainer
  question.
- **Coordinates included verbatim.** Prompts carry full 3D ligand
  coordinates for both poses (median ~7.1k characters). Descriptors are
  rounded to 4 significant figures; `inf` torsion-strain values (32 pose
  records) and missing Mogul ring counts (6 records) are rendered as
  recorded / "not recorded" rather than dropped.
- **A/B order not re-randomized.** Upstream order is already balanced
  (739 A / 761 B), so presentation order is preserved for fidelity.
- **Difficulty metadata** maps `good_maybe` to hard and `good_bad` to
  medium; this is adapter-assigned, not upstream.
- Oracle is the ground-truth letter from the upstream label; oracle
  verification checks adaptation/verifier correctness, not solvability.

## Installation / Prerequisites

- Python >= 3.11 and `uv` for task generation (no third-party dependencies).
- Harbor CLI (`uv tool install harbor`) and Docker for running tasks.
- Network access at generation time to download the pinned upstream CSVs,
  unless `--data-dir` points at local copies with matching checksums.
- Parity runs need a team-provisioned API key (`OPENAI_API_KEY`) for the
  2077AI endpoint and, for Harbor-side sandbox runs, a Daytona key.

## Troubleshooting

- `SHA-256 mismatch`: upstream data changed or the local copy is corrupt.
  Re-download from the pinned commit; do not bypass the checksum.
- Empty or malformed `answer.txt` scores 0 by design; the file must contain
  exactly `A` or `B` (surrounding whitespace and case are tolerated).
- Parity runner exits immediately if `OPENAI_API_KEY` is unset; use
  `--mock` for a keyless dry-run.

## Citation

```bibtex
@misc{pyrite2026,
  title = {Pyrite: A Benchmark for Protein-Ligand Pose Ranking Agents},
  author = {{Genesis Therapeutics}},
  year = {2026},
  eprint = {2611.14511},
  archivePrefix = {arXiv},
  url = {https://arxiv.org/abs/2611.14511}
}
```

Dataset license: CC BY 4.0, Copyright 2026 Genesis Therapeutics. Structures
are public RCSB PDB entries; cite the relevant PDB entries where appropriate.

## Authors & Contributions

- Original benchmark: Genesis Therapeutics.
- Harbor adapter: Debanshu Das.
