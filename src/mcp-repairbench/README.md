## MCP-RepairBench → Harbor Adapter


## Overview

- MCP-RepairBench (release v1.0.0), repair of real bugs in Model Context Protocol (MCP) software. Paper: arXiv 2611.39113. Code and data: https://github.com/mcp-repair/mcp-repair-bench (MIT; upstream source trees keep their own licenses).
- 60 cases from 25 repositories. This adapter converts all 60 (one Harbor task per case); nothing is excluded. Each task gives the agent a buggy checkout and the issue text; success is decided by upstream's behavioral oracle plus preservation checks, not by comparison with the developer patch.
- Main adaptation choices: see Notes & Caveats.

## What is MCP-RepairBench?

- The benchmark measures the capability of MCP repair, for software engineering processes. There are 60 cases, 25 repositories, it has 48 runtime-behavior evaluators and 12 configuration/package evaluators, pinned buggy and fixed revisions, offline evaluation.

## Adapter Features

- Pins the benchmark at tag `v1.0.0` (commit `70e3025`) and clones it into `~/.cache` on first use, or reads a local checkout via `--benchmark-dir`.
- Buggy source: downloaded at image build time from the public v1.0.0 GitHub release asset and verified by SHA-256. No evaluator code or fixed source is in the agent's container.
- Verification: upstream's `shared/case_runner.py` and the case's `repro.py` run unchanged from `/tests` (mounted only at verification time) in upstream's `--variant fixed --repo-dir` mode. Reward 1 only if the evaluator exits 0, otherwise 0.
- Oracle: `solution/fix.patch` (fixed tree minus buggy tree) is generated from the release archives, and the adapter checks that applying it to the buggy tree reproduces the fixed tree exactly. `solve.sh` applies it with `git apply`; no network is needed.
- Isolation: the agent phase allows only LLM API hosts (`network_mode = "allowlist"`). Grading runs in a separate verifier sandbox (`environment_mode = "separate"`, `tests/Dockerfile`) that receives only the agent's `/workspace/repo` (including its baseline `.git`) as an artifact.
- Grading outcome: reward 1 only when the upstream evaluator exits 0; reward 0 when it ran and rejected the candidate; if the evaluator cannot start (missing runner, import failure, missing artifact) `test.sh` writes no reward, so the trial is an error, not a failed repair.
- Environment: per-case base image and system packages are taken from the upstream case Dockerfile (python 3.12 for most cases, 3.11 for case 70, nodejs for case 114); `curl` is added for the download.
- `--condition issue-only|specified` selects the agent-visible text (default `issue-only`). `--split parity` writes a deterministic 16-task subset that covers all 8 fault groups and 16 of the 25 repositories (one case per repository; see `MCPRepairBenchAdapter.parity_subset`). Task names for `--condition specified` carry a `-specified` suffix so both conditions can coexist.
- The benchmark checkout must be the clean `v1.0.0` commit (`70e3025ee7008a10fb2d6d30a97cca08bca368d5`); otherwise generation stops unless `--allow-unpinned` is passed. The commit is recorded in each `task.toml`.

## Generated Task Structure

```
mcp-repairbench/
├── {task_id}/
│   ├── task.toml                 # Task configuration (agent and verifier network policy, artifacts)
│   ├── instruction.md            # Bug report and where the repository lives
│   ├── environment/
│   │   └── Dockerfile            # Agent sandbox: buggy source tree from the v1.0.0 release
│   ├── solution/
│   │   ├── solve.sh              # Oracle: applies fix.patch
│   │   └── fix.patch             # Fixed tree minus buggy tree
│   └── tests/
│       ├── Dockerfile            # Separate verifier sandbox
│       ├── test.sh               # Runs the upstream evaluator and writes the reward
│       ├── shared/               # Upstream runner (case_runner.py), unchanged
│       └── case/                 # Upstream repro.py and metadata.json for this case
```

Task IDs look like `case-0001-django-stateless-session`. Tasks generated with `--condition specified` end in `-specified`.

The adapter code lives in `src/mcp-repairbench/`:
```
src/mcp-repairbench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_mcp-repairbench.yaml          # Oracle run over the full dataset
├── run_mcp-repairbench_parity.yaml   # Proposed parity run
└── src/mcp_repairbench/
    ├── __init__.py
    ├── adapter.py                    # MCPRepairBenchAdapter
    ├── main.py                       # CLI
    └── task-template/                # task.toml, instruction.md, environment/, solution/, tests/
```

## Run Evaluation / Harness

### Running with Datasets Registry

Once the dataset is published, run:

```bash
# Oracle agent (reference solution)
harbor run -d mcp-repair/mcp-repairbench

# A specific agent and model
harbor run -d mcp-repair/mcp-repairbench -a <agent_name> -m "<model_name>"
```

Until then, generate the tasks locally (see [Usage](#usage-create-task-directories)) and use `-p` as below.

### Using Job Configurations

The configuration files are in `src/mcp-repairbench/`. From the repository root:

```bash
# Default configuration (oracle agent) on the locally generated dataset
harbor run -c src/mcp-repairbench/run_mcp-repairbench.yaml

# Without a configuration file, using a locally generated dataset
harbor run -p datasets/mcp-repairbench -a <agent_name> -m "<model_name>"

# Resume a previously started job
harbor job resume -p /path/to/jobs/directory
```

Results are saved in `jobs/` by default (configurable via `jobs_dir` in the YAML config).

### Running Individual Trial

```bash
# One task with the oracle
harbor trial start -p datasets/mcp-repairbench/<task_id> -a oracle

# One task with a specific agent and model
harbor trial start -p datasets/mcp-repairbench/<task_id> -a <agent_name> -m "<model_name>"
```

Trial outputs are saved in `trials/` by default (configurable via `--trials-dir`).

## Usage: Create Task Directories

```bash
cd src/mcp-repairbench
uv run mcp-repairbench --output-dir ../../datasets/mcp-repairbench
```

Available flags:
- `--output-dir` Directory to write generated tasks (default `datasets/mcp-repairbench` at the repo root)
- `--limit` Generate only the first N tasks
- `--overwrite` Overwrite existing tasks
- `--task-ids` Only generate specific case ids (for example `case_0001_django_stateless_session`)
- `--split parity` Generate the 15-task parity subset
- `--condition` `issue-only` (default) or `specified`
- `--benchmark-dir` Use a local checkout of mcp-repair/mcp-repair-bench at v1.0.0

## Comparison with Original Benchmark (Parity)

Parity has not been run yet. Plan (pending maintainer approval): 16-task stratified subset (`--split parity`), 3 runs per side, scores reported as mean ± sample SEM. Agent, exact model ID, upstream harness and input condition (`issue-only` by default) will be filled in once agreed.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| TODO | TODO | resolved rate | 3 | 16 (26.7%) | TODO | TODO |

Oracle: 60/60 tasks reach reward 1.0 (0 exceptions).

## Notes & Caveats

- Case 0052 (`case_0052_openai_assistant_module_name`): the upstream Dockerfile builds `FROM` a published arm64-only image rather than a base image. The adapter uses the default `python:3.12-slim` base with git, pytest and uv instead. The oracle passes on it, but the base differs from upstream.
- The agent's container includes a baseline git commit of the buggy tree so agents can use `git diff`; the upstream evaluator reads `MCP_BENCH_SOURCE.json`, not git state.
- Prompt: the instruction wraps the upstream agent-visible text with a short framing paragraph (repo location, fix in place). The original text is unchanged.
- Resource limits and timeouts (agent 1800 s, verifier 900 s, 2 CPUs, 4 GB) are adapter choices, not benchmark values.
- Case 0052 is also the case whose upstream buggy variant exits with code 1; per upstream's `docs/PRE_RELEASE_CASE_0052_CORRECTION.md` this is intended, and the release gate records the buggy variant failing and the fixed variant passing for all 60 cases. Because this adapter replaces its environment, I ran the `nop` agent on it as well: `nop` scores 0 on all 60 tasks, including this one, and the oracle scores 60/60.
- The verifier sandbox has network access. Most evaluators run offline, but cases such as `case_0210_milvus_sse_port` and `case_0211_neo4j_fakeredis_startup` install pinned dependencies with `uv` at verification time; upstream avoids this by pre-warming its published images, which this adapter does not rebuild. The agent phase, by contrast, is restricted to LLM API hosts.
- The agent's `/workspace/repo` is handed to the verifier including its baseline `.git` directory, because the upstream runner falls back to git metadata for trees without `MCP_BENCH_SOURCE.json` (for example `case_0027_pip_system_certs_stdout`).
- The unpatched upstream Docker images are linux/arm64 only; this adapter instead rebuilds each environment from the upstream Dockerfile's base image and package steps, which are multi-arch.

## Installation / Prerequisites

- Docker, Python 3.11+, `uv`, and the Harbor CLI (`uv tool install harbor`).
- Network access at image build and oracle time (GitHub release download).
- The agent container runs with the upstream pinned base images; no GPU needed.

## Troubleshooting

- Build failure while downloading the source archive: check access to `github.com/mcp-repair/mcp-repair-bench/releases/download/v1.0.0/`.
- Checksum mismatch: the release asset changed; regenerate against tag `v1.0.0`.

## Citation

```bibtex
@misc{taraghi2026mcprepair,
  title  = {Repairing Model Context Protocol Software: Fix Patterns, Benchmark, and Agent Evaluation},
  author = {Taraghi, Mina and Morovati, Mohammad Mehdi and Khomh, Foutse},
  year   = {2026},
  eprint = {2611.39113},
  archivePrefix = {arXiv}
}
```

## Authors & Contributions

Adapter built by Xiangnan He (GitHub: XiangnanHe). Original benchmark by Mina Taraghi, Mohammad Mehdi Morovati and Foutse Khomh.

## Acknowledgement

If you used API keys provided via [adapters/parity_api_instructions.md](../parity_api_instructions.md) for running parity experiments, please include the following acknowledgement:

> API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).