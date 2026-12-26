## LongRCA Bench → Harbor Adapter

**Notice:**
1. This is the template file for harbor adapter README. Please follow this structure and fill the contents and/or replace parts if necessary. If a prior version of the adapter code and README exists (i.e., under the `terminal-bench` repo), you could reuse some sections, but make sure they align with the new requirements and commands.
2. Make sure your default task preparation dir is `datasets/longrca-bench` instead of other default paths like `tasks/longrca-bench`. If the prior version is using a different path, please update it accordingly.
3. Read and understand our tutorial before you go — [agent version](https://www.harborframework.com/docs/datasets/adapters) or [human version](https://www.harborframework.com/docs/datasets/adapters-human).

## Overview

Describe at a high level what LongRCA Bench evaluates. Include:
- Task types, domains, languages, dataset size/splits
- Provenance (paper/repo), licensing notes, known constraints
- Any differences from similarly named benchmarks
- Explicitly state how many tasks are in this adapter and how that number is derived from the source benchmark
- Briefly mention the main modifications for adaptation (e.g., prompt changes for agents vs. LLMs, excluded tasks and reasons)

## What is LongRCA Bench?

Write a short paragraph explaining the original benchmark, goals, and audience. Link to the paper and/or site. Clarify scoring/metrics used in the original.

## Adapter Features

Bullet the notable features your adapter implements. Examples to tailor/remove:
- Automatic repo/data management (clone, cache, cleanup)
- Comprehensive task generation (schema extraction, solution validation, id mapping)
- Dockerized environments; language/toolchain support
- Evaluation specifics (pytest, judge, diff checks, speedups, resource limits)
- Prompt adaptations vs. the original harness (if any)

## Generated Task Structure

Show the on-disk layout produced by this adapter. Replace or extend as needed:
```
longrca-bench/
├── {task_id}/
│   ├── task.toml                 # Task configuration
│   ├── instruction.md            # Task instructions for the agent
│   ├── environment/              # Container definition
│   │   └── Dockerfile
│   ├── solution/                 # Oracle/golden solution (optional if original benchmark doesn't have one)
│   │   └── solve.sh
│   └── tests/                    # Test assets and scripts
│       └── test.sh               # Test execution script
```

And make sure your adapter code has a task-template directory that includes these files, even if they are empty or dummy. The adapter reads from the `task-template/` directory to replace/add contents and generate task directories correspondingly.

The adapter is scaffolded as a Python package via `uv init --package`. A typical adapter code directory looks as follows:
```
src/longrca-bench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
└── src/longrca_bench/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/
        │   └── Dockerfile
        ├── solution/
        │   └── solve.sh
        └── tests/
            └── test.sh
```

> **Note:** `adapter.py` should define a `<Benchmark>Adapter` class with a `run()` method if possible; `main.py` constructs the adapter and calls `run()` through the standard CLI flags.


## Run Evaluation / Harness
Harbor Registry & Datasets makes running adapter evaluation easy and flexible.

### Running with Datasets Registry

After registry publication, run

```bash
# Use oracle agent (reference solution)
harbor run -d longrca-bench/longrca-bench -a oracle

# Use your specified agent and model
harbor run -d longrca-bench/longrca-bench -a <agent_name> -m "<model_name>"
```

> [For adapter creators]: [Register the dataset with `dataset.toml`](../../docs/adapters.mdx#step-8-register-the-dataset).

However, if you choose to prepare the task directories locally and/or with custom versions/subsets for evaluation, you may either use `harbor run` or `harbor trial`. Instructions for using the adapter code to prepare task directories are provided in the [Usage](#usage-create-task-directories) section.

### Using Job Configurations
The example configuration file(s) for the adapter is provided under `src/longrca-bench`. You may either use `-c path/to/configuration.yaml` or `-p path/to/dataset` to run evaluation on the entire benchmark after preparing the task directories locally.

[Full](run_longrca-bench.yaml) · [Mini](run_longrca-bench_mini.yaml) · [Parity subset](run_longrca-bench_parity.yaml)

```bash
# From the repository root
# Run a job with the default adapter configuration
harbor run -c src/longrca-bench/run_longrca-bench.yaml

# Or run a job without configuration yaml but instead with locally prepared dataset path
harbor run -p datasets/longrca-bench -a <agent_name> -m "<model_name>"

# Resume a previously started job
harbor job resume -p /path/to/jobs/directory
```

Results are saved in the `jobs/` directory by default (configurable via `jobs_dir` in the YAML config).

### Running Individual Trial

For quick testing or debugging a single task:

```bash
# Run a single task with oracle (pre-written solution)
harbor trial start -p datasets/longrca-bench/<task_id> -a oracle

# Run a single task with a specific agent and model
harbor trial start -p datasets/longrca-bench/<task_id> -a <agent_name> -m "<model_name>"
```

Trial outputs are saved in the `trials/` directory by default (configurable via `--trials-dir`).


## Usage: Create Task Directories

```bash
uv run --frozen --project src/longrca-bench longrca-bench
```

Available flags:
- `--output-dir` — Directory to write generated tasks (defaults to `datasets/longrca-bench` relative to the working directory)
- `--limit` — Generate only the first N tasks
- `--overwrite` — Overwrite existing tasks
- `--task-ids` — Only generate specific task IDs

Tasks are written to `datasets/longrca-bench/` with one directory per task. Each task follows the structure shown in ["Generated Task Structure"](#generated-task-structure) above.

## Comparison with Original Benchmark (Parity)

Summarize how you validated fidelity to the original benchmark. Include a small table of headline metrics and a pointer to `parity_experiment.json`. Report each score as **mean ± sample SEM**.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| \<agent\>@\<agent_version\> | \<model\> | \<metric\> | \<n\> | \<size\> | \<x% ± y%\> | \<x% ± y%\> |

If there's a prior version parity experiment done in `terminal-bench`:
- If your parity for Harbor is a direct comparison to the original benchmark (which we recommend if claude-4.5-haiku is easily supported), then you may only include these scores and do not need to include the `terminal-bench` parity.
- However, if you are comparing to `terminal-bench` adapters, then please include both parity scores to show that "original <--> terminal bench adapter" and then "terminal bench adapter <--> harbor adapter".

Reproduction requirements and steps (mandatory):
- Which repo/fork and commit to use for the original benchmark; which scripts/commands to run; any env variables needed
- Which commands to run in Harbor to reproduce adapter-side results:
  ```bash
  harbor run -p datasets/longrca-bench-parity -a <agent> -m "<model>"
  ```
- How to interpret the results/scores; if metrics are non-trivial, briefly explain their computation

## Notes & Caveats

Call out known limitations, failing instances, large downloads, platform caveats, time/memory constraints, or evaluation differences vs. the original benchmark.

## Installation / Prerequisites

Adapters are managed as standalone uv Python packages. You can add or remove dependencies using `uv add` / `uv remove` from the adapter directory:

```bash
cd src/longrca-bench
uv add datasets  # add a dependency
uv remove datasets  # remove a dependency
```

List environment setup specific to this adapter (edit as needed):
- Docker installed and running
- Harbor installed and working (see main repository README)
- Python environment with dependencies:
  ```bash
  cd src/longrca-bench
  uv sync
  ```
- Dataset-specific steps (e.g., creds, downloads):
  - API keys for agents/models (export as environment variables)
  - Large docker images, toolchains, or dataset downloads
  - Any benchmark-specific dependencies

## Troubleshooting

List frequent issues and fixes (docker cleanup, timeouts, flaky tests, etc.).

## Citation

Provide BibTeX or links to cite the original benchmark (and this adapter if desired):
```bibtex
@article{<key>,
  title={<benchmark_name>: <paper title>},
  author={<authors>},
  year={<year>},
  url={<paper_or_repo_url>}
}
```

## Authors & Contributions
This adapter is developed and maintained by [<your_name>](mailto:<your_email>) from the Harbor team.

**Issues and Contributions:**
- Submit Issues and Pull Requests to the main repository
- Follow the project's coding style and commit guidelines

## Acknowledgement

If you used API keys provided via [Harbor Index](https://www.harbor-index.org/contribute) for running parity experiments, please include the following acknowledgement:

> API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).