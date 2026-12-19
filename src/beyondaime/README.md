# BeyondAIME

## Overview

This adapter converts all 100 problems in the [BeyondAIME test split](https://huggingface.co/datasets/ByteDance-Seed/BeyondAIME/tree/c705198ae1043810b1e1693bd879250b51a7a523)
into individual Harbor tasks. Each task scores one positive integer answer.
Dataset accuracy is the mean of the binary rewards.

## What is BeyondAIME?

ByteDance-Seed adapted high school and university mathematics competition problems
to test mathematical reasoning. The [dataset card](https://huggingface.co/datasets/ByteDance-Seed/BeyondAIME/blob/c705198ae1043810b1e1693bd879250b51a7a523/README.md)
describes the construction process and CC0-1.0 license. Each row supplies a
problem and its final answer.

## Adapter Features

- The generator checks the SHA-256 digest of the pinned Parquet file before reading it.
- Task IDs follow the one-based row order in that file. Selecting a subset preserves the IDs.
- The non-root solver has a writable `/app` directory and Python 3.12.
- Setup has network access so container-installed agents can install their tools.
  During solving, Harbor applies `no-network` and can allow the inference host for
  an installed agent. The separate verifier starts and runs offline.
- The image installs tmux 3.3a and asciinema 2.2.0 from the December 15, 2026
  Debian Bookworm snapshots and restores the normal package sources for setup.
- Harbor collects the declared answer file and stops the solver container before
  grading. A fresh verifier container receives the file at the same absolute path.
  The image contains neither the dataset nor the answer key.

## Generated Task Structure

```text
beyondaime-001/
├── task.toml                 # bytedance-seed/beyondaime-001
├── instruction.md            # Original problem and output instructions
├── environment/Dockerfile
├── solution/solve.sh         # Writes the released answer for oracle verification
└── tests/
    ├── test.sh               # Launches the isolated Python verifier
    └── verify.py             # Checks the integer and writes the reward
```

## Run Evaluation / Harness

The proposed registry name is `bytedance-seed/beyondaime`. Once published, use
`harbor run -d bytedance-seed/beyondaime -a oracle`.

For local verification, start Docker and run from the adapters repository root.
Use a new dataset directory so previous generations cannot enter either job.

```bash
mkdir -p datasets
root=$(mktemp -d "$PWD/datasets/check-XXXXXXXX")
(cd src/beyondaime && uv run --locked beyondaime --output-dir "$root/beyondaime")
harbor run -p "$root/beyondaime" -a oracle -n 5
harbor run -p "$root/beyondaime" -a nop -n 5
```

The oracle writes the released answer. The nop agent submits nothing. Check for
100 distinct tasks, 100 rewards, zero exceptions and matching task digests in
the two job lock files. Each oracle reward should be 1 and each nop reward 0.

On December 19, 2026, Harbor 0.30.0 on macOS arm64 recorded 100 oracle rewards
of 1 and 100 nop rewards of 0 in Docker. All 100 task digests matched across
the two runs. Every oracle answer transferred successfully. Neither run had
exceptions, retries or cancellations.

## Usage: Create Task Directories

From the adapters repository root, generate the complete split.

```bash
cd src/beyondaime
uv sync --locked
uv run --locked beyondaime --output-dir ../../datasets/beyondaime
```

For an offline conversion, supply a local copy of the same `data/test.parquet`.
Use a separate output directory for subsets so that previous tasks cannot enter a run.

```bash
uv run --locked beyondaime --source /path/to/test.parquet \
  --task-ids beyondaime-001 beyondaime-042 --output-dir ../../tmp/beyondaime-subset
```

Without `--output-dir`, the CLI writes to `datasets/beyondaime` relative to the
current working directory. The full-split command sets the repository-level path.
The generator applies `--limit N` after filtering in source order. Existing task
directories are skipped by default. Use `--overwrite` to replace selected task
directories including their contents. The convenience config
`harbor run -c src/beyondaime/run_beyondaime.yaml` evaluates everything in
`datasets/beyondaime` from the repository root.

## Comparison with Original Benchmark (Parity)

Model parity is pending coordination with Harbor. ByteDance-Seed provides no
executable harness. The [proposed reference runner](https://github.com/jayaraopratik/adapters/tree/4ba06a910192b1d28ed30c4e03b04a7e1af0d8f7/reference/beyondaime)
reads the original Parquet rows, builds each prompt independently and checks the
submitted integer on the host. The proposed agent on both sides is Terminus-2.
The reference revision predates the dated package sources. To match images,
extract the reference code to a new directory and use the adapter's Dockerfile
there. From the adapter repository root, with `REFERENCE_REPO` pointing to a
local clone of [the fork](https://github.com/jayaraopratik/adapters) containing
the reference commit, run

```bash
ref=$(mktemp -d)
git -C "$REFERENCE_REPO" archive 4ba06a910192b1d28ed30c4e03b04a7e1af0d8f7:reference/beyondaime | tar -x -C "$ref"
cp src/beyondaime/src/beyondaime/task-template/environment/Dockerfile "$ref/environment/Dockerfile"
```

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| Pending | Pending | Accuracy | 0 | 100 available | Pending | Pending |

Check the reference prompts and Harbor configuration from the repository root
after generating the default dataset. Neither command calls a model.

```bash
(cd "$ref" && uv run --locked python run.py --dry-run)
harbor run -c src/beyondaime/run_beyondaime.yaml --dry-run
```

After the team agrees on the protocol, check 5–10 tasks on each side, then
one full run per side before scaling to three. Record each run's accuracy,
the mean and sample standard error, and whether the run ranges overlap.

Before reporting a Harbor parity score, check every answer transfer from the
repository root. Set `JOB_DIR` to the completed job directory for each pilot
and full run.

```bash
python3 src/beyondaime/tests/check_artifacts.py "$JOB_DIR"
```

The check requires one `status: "ok"` entry and a local answer file per trial.
A missing submission and a failed download can both leave the verifier with
no file. Investigate flagged trials before accepting a run. Keep genuine
non-submissions as zeros and repeat a run affected by transfer failures.
The nop control deliberately omits the answer, so it should fail this check.

## Notes & Caveats

The only addition to each problem is a request to write the final integer to
`/app/answer.txt`. There is no three-digit limit. The verifier accepts a single
sequence of ASCII digits with optional leading zeros and surrounding ASCII
whitespace. It rejects missing files, links, nonregular files, files over
4 KiB, expressions, and extra text. The file convention and parser are adapter
choices because the release does not specify a submission format.

The verifier writes a reward only after completing the comparison. A missing
answer scores zero. An unexpected checker failure leaves the reward absent so
Harbor reports an error. A timed-out agent can still earn credit for an answer
it wrote before the timeout.

The source revision is `c705198ae1043810b1e1693bd879250b51a7a523`.
The expected SHA-256 is `969750458ae4796e783b6b5ae004cf48587f10683bd5b5ac00220c50561e1df6`.
The adapter includes every row. No question text is normalized or reworded.

## Installation / Prerequisites

Use Python 3.12 and uv for generation. Install Harbor separately with
`uv tool install --python 3.12 harbor==0.30.0`. Local execution requires Docker
with Compose. Generation and the offline unit tests do not require Docker or a model key.

```bash
# From src/beyondaime
uv run --locked python -m unittest discover -s tests -v
uv run --locked python tests/check_release.py
```

The second command checks the pinned release. Pass `--source /path/to/test.parquet`
for offline use. It generates a fresh split and tests five submissions per row,
covering the published answer, a wrong answer, an empty file, a missing file
and multiple answers. It needs no Docker daemon, agent or model.

## Troubleshooting

- For a checksum mismatch, download the pinned Parquet file again and check for a Git LFS pointer.
- For a missing dataset, run the Harbor command from the repository root and check the output path.
- For a zero reward, check that the file contains just the integer, without Markdown or a boxed expression.

## Citation

```bibtex
@misc{bytedance_seed_2025_beyondaime,
  author = {{ByteDance-Seed}},
  title = {BeyondAIME: Advancing Math Reasoning Evaluation Beyond High School Olympiads},
  year = {2025},
  publisher = {Hugging Face},
  url = {https://huggingface.co/datasets/ByteDance-Seed/BeyondAIME}
}
```

## Authors & Contributions

The [release citation](https://huggingface.co/datasets/ByteDance-Seed/BeyondAIME/blob/c705198ae1043810b1e1693bd879250b51a7a523/README.md#citation)
credits ByteDance-Seed as the sole author. The task metadata follows that citation.
[Pratik Jayarao](https://github.com/jayaraopratik) contributed the Harbor adapter.
