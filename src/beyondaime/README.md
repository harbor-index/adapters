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
- The container runs offline. The solver has a writable `/app` directory and Python 3.12.
- The verifier compares integers locally. The image contains neither the dataset nor the answer key.

## Generated Task Structure

```text
beyondaime-001/
├── task.toml                 # bytedance-seed/beyondaime-001
├── instruction.md            # Original problem and output instructions
├── environment/Dockerfile
├── solution/solve.sh         # Writes the released answer for oracle verification
└── tests/
    ├── test.sh               # Records the reward at /logs/verifier/reward.txt
    └── verify.py             # Parses the submitted integer
```

## Run Evaluation / Harness

The proposed registry name is `bytedance-seed/beyondaime`. Once published, use
`harbor run -d bytedance-seed/beyondaime -a oracle`.

For local verification, generate the dataset using the next section, start Docker,
then run from the adapters repository root.

```bash
harbor run -c src/beyondaime/run_beyondaime.yaml
```

The config selects the oracle and runs up to four tasks concurrently. The oracle
writes the released reference integer. Its score measures whether the task and
verifier work together.

On December 18, 2026, the local Docker oracle passed all 100 tasks with a mean
reward of 1.000 and zero exceptions using Harbor 0.30.0 on macOS arm64.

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

The generator applies `--limit N` after filtering in source order. Existing task
directories are skipped by default. Use `--overwrite` to replace selected task
directories including their contents.

## Comparison with Original Benchmark (Parity)

Parity is pending. The public release supplies the data without an executable
agent harness. The proposed comparison uses the pinned rows directly on the
reference side and generated tasks on the Harbor side. Both sides should use
the same prompt, file convention, tools, sandbox, agent version, dated model
and sampling settings. The reference scorer should compare against the Parquet
answers independently.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| Pending | Pending | Accuracy | 0 | 100 available | Pending | Pending |

The following command checks the local Harbor configuration without calling a model.

```bash
harbor run -c src/beyondaime/run_beyondaime.yaml --dry-run
```

After the team agrees on the protocol, check 5–10 tasks on each side, then
one full run per side before scaling to three. Record each run's accuracy,
the mean and sample standard error, and whether the run ranges overlap.

## Notes & Caveats

The only addition to each problem is a request to write the final integer to
`/app/answer.txt`. There is no three-digit limit. The verifier accepts a single
sequence of ASCII digits with optional leading zeros and surrounding ASCII
whitespace. It rejects missing files, links, nonregular files, files over
4 KiB, expressions, and extra text. The file convention and parser are adapter
choices because the release does not specify a submission format.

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
```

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

ByteDance-Seed created BeyondAIME. [Pratik Jayarao](https://github.com/jayaraopratik)
contributed the Harbor adapter.
