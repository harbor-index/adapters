# DCP-Bench-Open adapter

## Overview

This adapter integrates DCP-Bench-Open v0.3.0 into Harbor using the
original Python/CPMpy evaluator. It covers all 164 released problems
and 634 distinct instances.

Each Harbor task represents one modeling problem. The agent submits a
CPMpy model that must generalize across the available instances of that
problem.

The full Docker oracle achieved a reward of 1.0 on all 164 tasks.
We also conducted 72 measured model trials to compare the native and
Harbor evaluation workflows.

## What is DCP-Bench-Open?

DCP-Bench-Open is a constraint modeling benchmark developed by Kostis
Michailidis, Dimos Tsouros and Tias Guns. It evaluates the ability of
language models to translate natural-language descriptions of discrete
combinatorial problems into executable constraint models.

The benchmark includes satisfaction, minimization and maximization
problems with varying numbers of instances.

- [Original benchmark](https://github.com/DCP-Bench/DCP-Bench-Open)
- [Research paper](https://arxiv.org/abs/2506.06052)

## Adapter Features

We used 150 original problem descriptions directly and edited the remaining
14 to remove worked answers. The agent receives the problem description,
an embedded example, input-field annotations and the [CPMpy guide](src/dcp_bench_open/adapter.py#L67-L73).

For each problem, the agent implements a single `build(instance)` function.
The native evaluator checks the submitted model on every distinct selected
instance using the original resource limits, grading rules and optimization
criteria.

Harbor uses a fresh, separate verifier container. Only `/workspace/model.py`
transfers from the agent. A verifier-private Docker daemon runs the original
resource-limited candidate sandbox. The agent has no privileged Compose config,
Docker socket, reference model, solution, full dataset or held-out inputs.

## Generated Task Structure

Each generated task contains the following files and directories.

- `task.toml` defines the task configuration and resource limits.
- `instruction.md` describes the modeling problem and expected output.
- `environment/` contains the agent-facing environment and public inputs.
- `solution/` contains the trusted oracle model.
- `tests/` contains the native evaluator, reference data and grading scripts.

Harbor runs the verifier in a separate container. The verifier uses a
shared runtime containing the solver archive and runs the submitted
model inside the native resource-limited sandbox.

## Run Evaluation / Harness

After generating the task directories, run the Harbor oracle locally
using Docker.

```sh
# Full benchmark
harbor run -p datasets/dcp-bench-open -a oracle

# Parity sample
harbor run -p datasets/dcp-bench-open-parity -a oracle

# Single-task verification
harbor run -p datasets/dcp-bench-open/sudoku -a oracle -n 1
```

Use framework revision `96c86af3bc6d7e92f21fc771d21273be4714c8e9` (0.27.0 source).
It supports separate verifier artifacts and verifier-specific build definitions.
The scaffold was produced by installed Harbor 0.25.0, then updated to the current
adapter contract; scaffold version is not the experiment runtime version.

## Usage: Create Task Directories

Run the following commands from `src/dcp-bench-open` in the adapters
repository. Set `DCP_SOURCE` to the expanded DCP-Bench-Open v0.3.0 source
directory. The generator verifies the source files against pinned SHA-256
checksums before loading the reference code.

```sh
uv sync --frozen

export DCP_SOURCE=/path/to/DCP-Bench-Open-v0.3.0

# Full benchmark (164 tasks, 634 distinct instances)
uv run --frozen dcp-bench-open \
  --source-dir "$DCP_SOURCE" \
  --split full \
  --output-dir datasets/dcp-bench-open

# Measured parity sample (12 tasks, 46 distinct instances)
uv run --frozen dcp-bench-open \
  --source-dir "$DCP_SOURCE" \
  --split parity \
  --output-dir datasets/dcp-bench-open-parity
```

Use a fresh output directory for each split. Harbor discovers all task
directories under the supplied dataset path. The `--split pilot` option
reproduces the original four-problem selection.

`--limit`, `--overwrite` and `--task-ids` are supported. Pass `--controls-dir`
with `--control correct` to use the exact native control bytes on both sides;
without it, the correct model is reconstructed from the trusted AST. Task IDs accept source
underscores or generated hyphens. Negative controls use the reviewed control
files independently generated from the same release:

```sh
uv run dcp-bench-open --source-dir /path/to/v0.3.0-source \
  --solver-image-archive /path/to/cpmpy.tar \
  --solver-image-id sha256:ACTUAL_64_HEX_IMAGE_ID \
  --output-dir datasets/dcp-incorrect --control incorrect \
  --controls-dir /path/to/controls
# Also supported: --control unsat
# For suboptimal controls add:
# --control suboptimal --task-ids aircraft_landing fixed_charge
```

Control cases retain benchmark task names and use separate output directories.
Each task's manifest records the selected instances and control type.

The --split parity option reproduces the 12 problems and 46 distinct
instances selected for the measured parity experiments.

## Comparison with Original Benchmark (Parity)

We evaluated both workflows on the same 12 problems, covering 46 distinct
instances and 7.3% of the full benchmark. Each workflow completed three
independent runs, resulting in 72 measured trials. Ten preliminary smoke
trials were excluded from the reported scores.

The sample covers six satisfaction, three minimization and three
maximization problems, with one to six instances each.

[Deterministic selection and run rule](evidence/parity-selection.json)

> Retain the four already planned pilot IDs in slots 1–4. Add exactly the
> named slots 5–12 to cover additional structures, all three objective types
> and instance counts 1, 2, 3, 4, 5 and 6.
>
> For each named problem, take **every** distinct instance returned by the
> pinned native `available_instances()` in its original order.

Both workflows used Terminus 2 v2.0.0 and DeepSeek-V4.1-Flash-1017 through
OpenRouter with the same provider, temperature, execution limits and
problem inputs.

The primary metric is strict multi-instance accuracy. A problem passes
when the submitted model satisfies the native evaluator on every selected
instance. Eleven sampled problems have multiple instances.

Scores are reported as the mean ± sample standard error of the mean (SEM)
across three independent runs.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---|---|---|---|
| terminus-2@2.0.0 | deepseek/deepseek-v4.1-flash-1017 | Strict multi-instance accuracy | 3 | 11 multi-instance problems | 0.81818 ± 0.05249 | 0.84848 ± 0.03030 |
| terminus-2@2.0.0 | deepseek/deepseek-v4.1-flash-1017 | Embedded-example accuracy | 3 | 12 problems | 0.91667 ± 0.04811 | 0.94444 ± 0.02778 |
| terminus-2@2.0.0 | deepseek/deepseek-v4.1-flash-1017 | Strict task accuracy | 3 | 12 problems | 0.83333 ± 0.04811 | 0.86111 ± 0.02778 |

The observed score ranges overlap for all three metrics. The mean squared
error between the native and Harbor per-problem pass rates was 0.050505
across the 11 multi-instance problems.

- [Reproduction instructions for both workflows](https://github.com/baojian/DCP-Bench-Open/blob/73bdb2f789d31cf2dc2c154b5cf32b792c0fd957/harbor_parity/REPRODUCE.md)
- [Individual trial records and experiment summaries](https://github.com/baojian/DCP-Bench-Open/tree/73bdb2f789d31cf2dc2c154b5cf32b792c0fd957/harbor_parity/results)
- [Hugging Face parity submission](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/375)

For native controls, run the same model files and instance IDs with upstream:

```sh
python -m evaluation.check MODEL --problem ID --solver cpmpy_python --instance-ids IDS
```
For Harbor controls, generate the corresponding `--control` dataset and run the
oracle agent. Compare `/logs/verifier/native-result.json` with native result JSON,
including every evaluated instance, reason and unperformed ID. Negative controls
also write `native-instance-results.json`: independent calls on every selected
instance for diagnostics. The native aggregate reward determines the final
task outcome. The full-release oracle achieved a reward of 1.0 on all
164 tasks, covering 634 distinct instances with zero exceptions and zero retries.
[Full oracle verification results](https://github.com/baojian/adapters/blob/71494f9a902133dedbbdcb480cd746b6fb91a2d1/src/dcp-bench-open/evidence/public-package-oracle.json)

## Notes & Caveats

- We edited 14 of the 164 original problem descriptions to remove worked
  answers that could reveal the intended solution. Three of these problems
  appeared in the parity sample. Both workflows used the same edited descriptions.
- All generated tasks share a verifier runtime containing the solver image
  archive. Each task contains its own evaluation scripts, reference data
  and instance-selection metadata. The generated task directories contain
  no duplicated solver archives.
- Nested Docker requires privileged verifier containers, which Harbor lint
  reports. There is no host socket mount. Agent and candidate remain
  unprivileged; the candidate runs with upstream network, capability, PID,
  memory and read-only limits. Backend support beyond local Docker is untested.
- The Docker binary image defaults to `docker:28.2.2-dind`; override it with
  `--docker-binary-image docker:28.2.2-dind@sha256:...` for immutable builds.
  Record the actual solver and verifier image identities for every run.
- Native grading is output counterexample search, not full model equivalence.
  Overconstrained models can pass; zero-solution models fail. This is preserved.
- `json:0` duplicates the embedded example and is not a selectable ID. Native
  grading stops at the first failure; `instances_checked` counts passes only.
- Extra `name`/`note` metadata is excluded from agent-visible public input.
  The unchanged evaluator still passes its original instance dict to the
  isolated candidate during grading, as native evaluation does.
- No native evaluator modifications, timeout tolerance or scoring substitutions
  are introduced. All source hashes are checked before generation.
- Both evaluation workflows received identical problem descriptions,
  embedded examples, input annotations and [CPMpy guides](src/dcp_bench_open/parity-sample.json) across all 12
  sampled problems.
- The published tasks disable network access during the agent phase.
  The [measured parity experiments](parity_experiment.json) used the earlier network configuration.
- A 16-way build of the first public package verified 162 of 164 tasks. Two
  verifiers read another task’s case metadata and exited without a reward.
  The revised Dockerfiles give each variable input a content-specific source
  path and verify the bytes inside the image. The 24-way repeat passed all
  164 tasks and 634 distinct instances in 13 min 36 s, with zero exceptions
  and zero retries.
  [Per-task verification](evidence/public-package-oracle.json)
- The full Docker oracle passed all 164 tasks and 634 distinct instances.
  Daytona compatibility remains unverified, and registry publication
  is pending maintainer approval.

## Installation / Prerequisites

The adapter requires Linux/amd64, Docker Engine, Docker Compose, Python 3.12
or later, uv, and Harbor 0.27.0. Task generation requires the expanded
DCP-Bench-Open v0.3.0 source at commit
`3f7e121301e0ea4565e20d8ee0660e799686c194`.

The default build downloads checksum-verified runtime filesystems from the
[public runtime release](https://github.com/baojian/DCP-Bench-Open/releases/tag/harbor-runtime-v0.3.0-1).
The generator uses only Python standard-library modules.

From the adapters repository, validate with:

```sh
uv run python scripts/validate_adapter.py dcp-bench-open
```

## Troubleshooting

Inspect the Harbor trial's `verifier/test-stdout.txt`, `verifier/dockerd.log`,
`verifier/docker-load.log` and `verifier/native-result.json`. Native reason codes
distinguish invalid/suboptimal/no-solution failures from execution/reference
limits and infrastructure errors. A missing reward/result is an infrastructure
failure, not evidence of model inability. Do not count static checks as oracle
success.

## Citation

```bibtex
@misc{michailidis2025dcpbenchopen,
  title={DCP-Bench-Open},
  author={Kostis Michailidis and Dimos Tsouros and Tias Guns},
  year={2025},
  eprint={2506.06052},
  archivePrefix={arXiv}
}
```
https://arxiv.org/abs/2506.06052
Upstream license: Apache-2.0; source attribution remains in the copied dataset
files and `SOURCES.md`.

## Authors & Contributions

Baojian Zhou contributed the Harbor adapter, implemented the integration with
the native evaluator, and conducted the oracle and model parity experiments
with Codex assistance.

The original benchmark, evaluator and reference models were developed by
Kostis Michailidis, Dimos Tsouros and Tias Guns.

- [Harbor adapter PR #48](https://github.com/harbor-index/adapters/pull/48)
- [Dataset PR #378](https://github.com/harbor-framework/harbor-datasets/pull/378)
- [Parity evidence PR #375](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/375)
