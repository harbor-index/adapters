# NL2Repo-Bench → Harbor Adapter

## Overview

NL2Repo-Bench asks a coding agent to build a complete Python repository from a natural-language specification. The upstream set has 104 tasks, each with a hidden pytest suite and a published eval image. This adapter ships the 71 whose image contains a reference repository. The reward is the upstream `passed / test_case_count`, so a suite that skips tests scores below 1 even when nothing failed.

- **Task types**: 0-to-1 repository generation
- **Domains**: Python libraries across web, data, ML, and utilities
- **Languages**: Python
- **Dataset size**: 71 tasks adapted from the 104 public ones. The other 33 have no usable reference repository in the eval image, or that repository's own tests do not pass.
- **Provenance**: [NL2Repo-Bench paper](https://arxiv.org/abs/2512.12730), [upstream repo](https://github.com/multimodal-art-projection/NL2RepoBench)
- **Modifications**: Specs are pinned to commit `781a1da1ee41fb8edb0bed22f586d69111610edf`. A one-line workspace path is prepended to each instruction. Scoring still uses the upstream success rate.

## What is NL2Repo-Bench?

NL2Repo-Bench evaluates whether a coding agent can create a runnable repository from scratch. The upstream harness runs OpenHands 0.56. After the agent finishes, a post-processor strips packaging files and any tests the agent wrote, copies the workspace onto a per-task image at `ghcr.io/multimodal-art-projection/nl2repobench/<task>:1.0`, and runs that task's command list (usually `pip install -e .` and pytest).

The score for a task is `min(passed / test_case_count, 1)`, where `passed` is parsed from pytest output and `test_case_count` comes from the upstream `test_case_count.txt`. The paper is [NL2Repo-Bench: Towards Long-Horizon Repository Generation Evaluation of Coding Agents](https://arxiv.org/abs/2512.12730).

## Adapter Features

- **Pinned upstream specs**: task prompts, commands, and expected test counts are read from `NL2RepoBench@781a1da`.
- **Hidden tests stay hidden**: the agent image deletes `/workspace` (where the eval image leaves the pytest suite). The verifier restores those files from `/tests` only after the agent exits, then strips agent-written tests and packaging files the same way the upstream post-processor does.
- **Oracle from the eval image**: `solution/gold` is the `/project` tree captured from the image layer that copied the reference repository, before that tree was deleted in the published image.
- **Same metric**: reward written to `/logs/verifier/reward.txt` is `min(passed / test_case_count, 1)`, matching upstream when pytest exits 0 or 1. Skips stay in the denominator and are printed on the verifier line (`skipped=`). **Difference from upstream:** if any pytest command exits with a code other than 0 or 1, the reward is capped at `(test_case_count - 1) / test_case_count` even when `passed` already covers the denominator. Upstream's post-processor ignores the exit code and can still return 1.0, for example when a second pytest command exits 4 on a missing file after the first command passed every expected test. None of the 71 oracle runs hit that cap.
- **Parity split**: `--split parity` regenerates a fixed 10-task subset (10% of 104, evenly spaced over the sorted task list).
- **No custom Harbor agent**: parity should use OpenHands 0.56, matching the upstream runner. That agent is not reimplemented here.

## Generated Task Structure

```
datasets/nl2repo/
└── {task_id}/
    ├── task.toml
    ├── instruction.md
    ├── environment/
    │   └── Dockerfile          # FROM the task's ghcr eval image, workspace wiped
    ├── solution/
    │   ├── solve.sh
    │   └── gold/               # reference repository from the eval image
    └── tests/
        ├── test.sh
        ├── grade.py
        ├── meta.json           # commands, test count, upstream commit
        ├── hidden/             # tests restored at verify time
        └── baseline/           # image packaging files restored after the strip
```

Adapter code:

```
src/nl2repo/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_nl2repo.yaml
└── src/nl2repo/
    ├── adapter.py
    ├── main.py
    └── task-template/
```

## Run Evaluation / Harness

Oracle check on generated tasks:

```bash
cd src/nl2repo
uv run nl2repo --output-dir ../../datasets/nl2repo --task-ids aiofiles --overwrite
cd ../..
harbor run -c src/nl2repo/run_nl2repo.yaml -p datasets/nl2repo/aiofiles -a oracle
```

Full dataset, after it is published:

```bash
harbor run -d nl2repo/nl2repo
```

## Usage: Create Task Directories

```bash
cd src/nl2repo
uv sync
uv run nl2repo --output-dir ../../datasets/nl2repo
uv run nl2repo --split parity --output-dir ../../datasets/nl2repo-parity
uv run nl2repo --task-ids aiofiles math-verify --limit 1 --overwrite --output-dir /tmp/nl2repo
```

Generation downloads each task's eval image layers from GHCR and the spec files from GitHub. It needs network access. Blobs are cached under `~/.cache/nl2repo-adapter/`.

## Comparison with Original Benchmark (Parity)

Parity has not been run. The plan, to confirm before any API spend:

- Agent: OpenHands pinned to 0.56, the version named in the upstream README. Harbor's OpenHands agent must be that same version. No other agent is substituted for the comparison.
- Model: DeepSeek 4.1 Flash, unless the team asks for a different model.
- Tasks: `uv run nl2repo --split parity` (7 of 71 adapted tasks, evenly spaced on the sorted name list, about 9.9%). The other 33 upstream tasks are not adapted.
- Runs: 3 per side, after a smaller sanity check on both sides.
- Metric: mean success rate ± sample SEM. A match is overlapping run ranges.
- Unfinished pytest: if a Harbor trial's verifier line has `pytest_exit` containing a code other than 0 or 1, list that trial next to the parity numbers. The cap above is the only scoring difference from upstream, and it did not apply to the oracle.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
| --- | --- | --- | --- | --- | --- | --- |
| openhands@0.56 | deepseek-v4.1-flash | success_rate | 0 | 7 | not run | not run |

Reproduction commands, once the plan is confirmed and keys are available:

```bash
# Harbor side
cd src/nl2repo
uv run nl2repo --split parity --output-dir ../../datasets/nl2repo-parity --overwrite
harbor run -p datasets/nl2repo-parity -a openhands -m deepseek/deepseek-v4.1-flash

# Original side: multimodal-art-projection/NL2RepoBench@781a1da
# Set config.json proNameList to the same 10 tasks and the same model,
# using the OpenHands 0.56 images documented in that repo's readme.
```

## Notes & Caveats

- The upstream prompt does not say `/workspace`. This adapter adds one sentence so the agent writes the repo where the eval image and the post-processor expect it. Use that same sentence on the original side if you compare scores.
- Hidden tests are removed from the agent filesystem. They are not a secret against an agent that can read image history; they are absent from the running container, which matches the upstream split between the OpenHands runtime and the eval image.
- The oracle is the reference repository baked into the eval image. It is the upstream project the tests were written for, not a fresh solution written for this adapter.
- Pytest runs as the image's `nonroot` user. The image build does the same. As root, `os.access` checks pass when the tests expect them to fail. `pip install` still runs as root so it can write into the image's site-packages. The grader avoids `Path.unlink(missing_ok=...)` because some eval images ship Python older than 3.8.
- Packaging files (`setup.cfg`, `tox.ini`, `pyproject.toml`, and the rest of the upstream strip list) are deleted from the agent workspace, then the copies captured from the reference tree are restored. That matches the eval image: Docker COPY does not delete a file the agent stopped shipping, so tests still see the image's own config. `autopep8` checks those paths.
- Some eval images copy in the reference repository (`/project`, `/arguably`, or the image `WORKDIR`). Others copy only the tests, or only a Python install under `/usr` or `/home`. Generation skips a task when the image has no reference tree. A copy into `/usr` or `/home` is not that tree, and the agent image does not delete those directories.
- Thirty-three tasks are not generated. Twenty-five images have no usable reference repository (`python-fsutil`'s source files in the image are null bytes). Eight reference repositories fail their own tests: `gitingest` and `mootdx` (live network services), `google-images-download` (the Google endpoint no longer returns the error string the test expects), `graphneuralnetwork` (unpinned `networkx` removed `from_scipy_sparse_matrix`), `pylama`, `python-pytest-cases`, `pytorch-grad-cam`, and `pytz` (the image has no `zdump.out`, which one test reads).
- Under `passed / test_case_count`, 65 adapted tasks score 1.0. Six score below 1.0 only because the suite skipped tests the denominator still counts: `databases` 142/154, `rich-click` 139/145, `cookiecutter` 377/381, `python-dotenv` 207/209, `cerberus` 248/249, `pypinyin` 964/966. Those skips are on the verifier line. Parity has not been run.
- Some tasks install heavy Python stacks. Agent timeout is 4 hours and the verifier timeout is 30 minutes, with 2 CPUs, 4 GB RAM, and 20 GB disk.
- `--split parity` indices: sort the adapted names, take 7 positions across that list at even spacing (`round(i * (n - 1) / 6)`).

## Installation / Prerequisites

- Python 3.11+ and `uv`
- Harbor CLI (`uv tool install harbor`) to run tasks
- Docker, for building the per-task eval images
- Network access to `github.com` and `ghcr.io` when generating tasks and when the verifier runs `pip install`

```bash
cd src/nl2repo
uv sync
```

## Troubleshooting

- **GHCR 401 while generating**: the adapter requests an anonymous pull token per image. Confirm the image `ghcr.io/multimodal-art-projection/nl2repobench/<task>:1.0` still exists.
- **Verifier reward stays 0**: the pytest summary did not contain `N passed`, or `test_case_count` is the denominator and only a fraction of tests passed. Check verifier logs for the printed command output.
- **`pip install` fails offline**: the verifier runs the upstream install command and needs network access, or the image's existing site-packages must already satisfy the project.
- **Task directory already exists**: pass `--overwrite`.

## Citation

```bibtex
@article{ding2025nl2repo,
  title={NL2Repo-Bench: Towards Long-Horizon Repository Generation Evaluation of Coding Agents},
  author={Ding, Jingzhe and Long, Shengda and Pu, Changxin and Zhou, Huan and Gao, Hongwan and others},
  journal={arXiv preprint arXiv:2512.12730},
  year={2025},
  url={https://arxiv.org/abs/2512.12730}
}
```

## Authors & Contributions

- **Adapter**: Manan Dey ([manandey](https://github.com/manandey))
- **Benchmark**: NL2Repo-Bench authors listed in `task.toml` and the paper above
