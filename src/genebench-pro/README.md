# GeneBench-Pro

## Overview

This adapter converts all ten public GeneBench-Pro cases to Harbor tasks using
OpenAI’s release at `eb75a3c0996b3cedcc9af685bad02fd166848fa2`.
[OpenAI public package](https://huggingface.co/datasets/openai/genebench-pro-public-package)

## What is GeneBench-Pro?

GeneBench-Pro evaluates multistage statistical reasoning in genomics and
biomedicine. Each case supplies a scientific question, local data files, and a
problem-specific JSON answer format.

## Adapter Features

- Packages each case’s original inputs at their released paths.
- Runs OpenAI’s unchanged grader in Harbor’s separate verifier. The grader’s
  `passed` decision maps to reward 1 or 0.
- Uses OpenAI’s released reference answers for the oracle.

## Generated Task Structure

```text
datasets/genebench-pro/<upstream_eval_id>/
├── LICENSE
├── instruction.md
├── task.toml
├── environment/
│   ├── Dockerfile
│   ├── LICENSE.dataset
│   ├── requirements.in
│   ├── requirements.txt
│   └── data_files/
├── solution/
│   ├── solve.sh
│   └── eval_answer.json
└── tests/
    ├── LICENSE
    ├── test.sh
    ├── verify.py
    ├── eval_config.json
    └── reference_grader.py
```

Harbor task names follow `openai/genebench-pro-<normalized-eval-id>`.

## Run Evaluation / Harness

After generating the tasks, run the full oracle from the adapters repository
root with the verified Harbor release.

```bash
uvx --python 3.13 --from harbor==0.27.0 harbor run -c src/genebench-pro/run_genebench-pro.yaml
```

## Usage: Create Task Directories

Generate the tasks from the adapters repository root.

```bash
uv run --project src/genebench-pro genebench-pro --output-dir datasets/genebench-pro
```

Use `--limit` or `--task-ids` to select cases. Use `--overwrite` to replace
existing task directories.

## Comparison with Original Benchmark (Parity)

The fork adds a Codex runner for OpenAI’s release. Check out the linked revision
in `../genebench-pro` and follow its Daytona setup.
[GeneBench-Pro GitHub fork](https://github.com/nbzy1995/genebench-pro/blob/27e290f3e6f41220628e3c9a752a373b517af89d/README.md#codex-integration)

Set `PARITY_DIR` to the absolute path of the parity bundle’s `adapters/genebench-pro`
directory containing `config.yaml`. Generate the tasks from the adapters
repository root.

```bash
uv run --project src/genebench-pro genebench-pro --output-dir "$PARITY_DIR/tasks"
```

Create one Daytona snapshot per Harbor task from the shared snapshot. Copy the
task’s data files and license to the paths in its generated Dockerfile and name
the snapshot after its short name, such as `genebench-pro-wf-selection`.

Complete both sides of `run-1` before repeating the pair for `run-2` and `run-3`.

```bash
(cd ../genebench-pro && uvx uv@0.13.10 run --python 3.12.16 --with daytona==0.234.0 codex_agent.py \
  --environment daytona --model gpt-5.6-luna --reasoning-effort low \
  --output-dir "$PARITY_DIR/original_parity/run-1")

(cd "$PARITY_DIR" && uvx --python 3.13.7 \
  --from 'harbor[daytona] @ git+https://github.com/harbor-framework/harbor.git@cf4bd0043f4e3a91847edf1b799343caf74cf182' \
  --with daytona==0.234.0 harbor run -c config.yaml --job-name run-1)
```

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| `codex@0.167.0-alpha.4.1` | `gpt-5.6-luna` | Task pass rate | 3 planned per side | 10 (100%) | Pending | Pending |

Dataset and Hugging Face parity PRs are pending.
[Adapter PR](https://github.com/harbor-index/adapters/pull/1)

## Notes & Caveats

- OpenAI’s README describes different provenance wording from the released tasks.
  Both sides keep the released wording and append the input paths and the
  `eval_answer.json` submission instruction. The task runs in `/workspace`.
- The release provides no runtime image. The adapter supplies Python and R and
  sets a one-hour agent limit.
- The upstream checksum list has stale entries for the README and license. The
  adapter verifies the task inputs and grading files and copies the license from
  the pinned release.
- The reference grader scores the answer fields. Missing or malformed submissions
  earn zero. Unexpected grader errors fail verification.
- The parity plan uses the undated `gpt-5.6-luna` alias supplied by 2077AI.

## Installation / Prerequisites

Task generation requires Python 3.11+ and uv. Local Harbor runs use Docker.

## Troubleshooting

For grading diagnostics, see
`jobs/genebench-pro/<job>/<trial>/verifier/test-stdout.txt`.

## Citation

```bibtex
@article{li2026genebenchpro,
  title = {GeneBench-Pro: Evaluating Multistage Statistical Reasoning in Genomics, Quantitative Biology, and Translational Biomedicine},
  author = {Li, Jeremy and Shringarpure, Suyash and Wong, Edmund and Ho, Andrew},
  year = {2026},
  journal = {bioRxiv},
  doi = {10.64898/2026.06.29.735386},
  url = {https://www.biorxiv.org/content/10.64898/2026.06.29.735386v4}
}
```

## Authors & Contributions

GeneBench-Pro by Jeremy Li, Suyash Shringarpure, Edmund Wong, and Andrew Ho.
Harbor adaptation by Yang Zhou.
