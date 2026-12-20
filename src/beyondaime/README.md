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
- The non-root solver works in `/app` and keeps its home in `/home/solver`.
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

After publication, the proposed registry command for a model evaluation is
`harbor run -d bytedance-seed/beyondaime -a terminus-2 -m "$MODEL"`.
Set `MODEL` to a provider and model ID and configure the provider credentials.
For a local evaluation, generate the split below and replace
`-d bytedance-seed/beyondaime` with `-p datasets/beyondaime`.

**Check the adapter without a model.** Start Docker and run these controls
from the repository root in a fresh directory. The oracle writes the published
answer. The nop agent submits nothing. Both exercise the same verifier.

```bash
mkdir -p datasets
root=$(mktemp -d "$PWD/datasets/check-XXXXXXXX")
(cd src/beyondaime && uv run --locked beyondaime --output-dir "$root/source/beyondaime")
uv run --python 3.12 src/beyondaime/tests/roundtrip.py "$root/source/beyondaime" "$root/beyondaime"
harbor run -p "$root/beyondaime" -a oracle -n 5 --jobs-dir "$root/jobs" --job-name oracle
harbor run -p "$root/beyondaime" -a nop -n 5 --jobs-dir "$root/jobs" --job-name nop
python3 src/beyondaime/tests/check_artifacts.py "$root/jobs/oracle" --compare-with "$root/jobs/nop"
```

The [archive check](tests/roundtrip.py) uses Harbor 0.30.0 to package and
extract each task locally. It checks task hashes, compares the resolved agent
and verifier resources, and flags conflicting Docker build inputs with the
same path, size and permissions after timestamp normalization.
Harbor uploads the tests to a fresh verifier at runtime, keeping the answers
out of the image. Nothing is published.

Expect 100 distinct tasks with matching digests, 100 oracle rewards of 1 and
100 nop rewards of 0. On December 20, 2026, both Docker controls produced
these results on macOS arm64 with Harbor 0.30.0. All oracle answers transferred
successfully. Neither run had exceptions, retries or cancellations.

## Usage: Create Task Directories

From the adapters repository root, generate the complete split.

```bash
cd src/beyondaime
uv sync --locked
uv run --locked beyondaime --output-dir ../../datasets/beyondaime
```

For an offline conversion, supply a local copy of the same `data/test.parquet`.

```bash
uv run --locked beyondaime --source /path/to/test.parquet \
  --task-ids beyondaime-001 beyondaime-042 --output-dir ../../tmp/beyondaime-subset
```

The default output is `datasets/beyondaime` relative to the current directory.
The full-split command explicitly targets the repository root. Use distinct full task IDs
such as `beyondaime-001`. The generator filters in source order before applying
`--limit`.

Rerunning the command skips identical tasks. If a task differs, generation stops
before installing any changes. Use a fresh directory to keep edits, or pass
`--overwrite` to replace only the selected tasks. If installation fails, the
generator restores the previous tasks. A full conversion also rejects unexpected
task directories. Always use a separate destination for a subset.

From the repository root, `harbor run -c src/beyondaime/run_beyondaime.yaml`
runs the oracle on everything in `datasets/beyondaime`. Run the full conversion
first so it can catch stale files.

## Comparison with Original Benchmark (Parity)

Model parity is pending coordination with Harbor. ByteDance-Seed provides no
executable harness. The [proposed reference runner](https://github.com/jayaraopratik/adapters/tree/ba42b129937b9a35785085e79362db2f21523138/reference/beyondaime)
reads the original Parquet rows, builds each prompt independently and checks the
submitted integer on the host. It uses Harbor 0.30.0's `Terminus2` agent and
`DockerEnvironment` on the reference side. The prompt construction and
scorer are independent of the adapter. Confirm this design with the
maintainers before spending model credits.

The reference includes the same Dockerfile and switches from public setup
to offline solving. To check the pinned copy, set `REFERENCE_REPO` to a
local clone of [the fork](https://github.com/jayaraopratik/adapters) containing
the reference commit. From the adapter repository root, run

```bash
ref=$(mktemp -d)
git -C "$REFERENCE_REPO" archive ba42b129937b9a35785085e79362db2f21523138:reference/beyondaime | tar -x -C "$ref"
cmp src/beyondaime/src/beyondaime/task-template/environment/Dockerfile "$ref/environment/Dockerfile"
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

**Audit each Harbor pass.** From the repository root, set `JOB_DIR` to a
completed single-sample job. The default is the full split. For a pilot, append
`--task-ids` and the exact IDs. Use `--compare-with` to check the same IDs and
task digests against another job.

```bash
python3 src/beyondaime/tests/check_artifacts.py "$JOB_DIR"
```

The checker matches each result to its lock and reward file. It flags retries,
cancellations, unexplained errors and missing transfers. A solver timeout can
still have a valid reward. Inspect the trial log for every missing answer.
Only use `--confirmed-missing` with IDs independently confirmed to have made
no submission. These keep their zero. Record transfer failures separately
and rerun affected comparisons. The nop control intentionally fails the default
transfer check.

## Notes & Caveats

**Network and resource requirements.** Switching from public setup to
`no-network` during solving requires a backend with dynamic network policies.
Harbor 0.30.0 rejects this switch at trial startup on static backends such as
Runloop, SkyPilot, Blaxel and Mosaic, and on Docker hosts without egress
sidecar support. The separate verifier stays offline. Both environments
request one CPU, 2 GiB of memory, 10 GiB of storage and zero GPUs. The verifier
repeats these values because Harbor replaces the environment table when
resolving a separate verifier.

**Package availability.** The snapshot pins the terminal tools. The image
restores rolling Bookworm mirrors before agent setup, so additional packages
installed by the agent can vary. On cloud workers without a shared build
cache, concurrent requests to `snapshot.debian.org` may return HTTP 429 or 503.
Use a shared layer cache or lower build concurrency if the three apt retries
are exhausted.

The solver image supplies Python 3.12 with the standard library. It does
not include SymPy, NumPy or mpmath. Both sides use this same tool set.

The only addition to each problem is a request to write the final integer to
`/app/answer.txt`. There is no three-digit limit. The verifier accepts a single
sequence of ASCII digits with optional leading zeros and surrounding ASCII
whitespace. Both prompts explicitly exclude commas and LaTeX. The verifier
rejects missing files, links, nonregular files, files over 4 KiB, expressions
and extra text. The file convention and parser are adapter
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
uv run --locked pytest
uv run --locked pytest --import-mode=importlib
uv run --locked python -m unittest discover -s tests -v
uv run --locked python tests/check_release.py
```

The last command checks the pinned release. Pass `--source /path/to/test.parquet`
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
