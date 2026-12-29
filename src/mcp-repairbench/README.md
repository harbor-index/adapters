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
├── run_mcp-repairbench_parity.yaml   # Harbor-side parity run (claude-code, claude-haiku-5-5)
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
- `--split parity` Generate the 16-task parity subset
- `--condition` `issue-only` (default) or `specified`
- `--benchmark-dir` Use a local checkout of mcp-repair/mcp-repair-bench at v1.0.0

## Comparison with Original Benchmark (Parity)

Parity compares the Harbor adapter with the upstream benchmark workflow (prepare, repair, evaluate) under the same agent, model, prompt and limits. It ran on a 16-case stratified subset (all 8 fault groups, 16 of 25 repositories; `--split parity`), `issue-only` condition, 3 runs per side. Scores are the resolved rate in percent, mean ± sample SEM.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.353 | claude-haiku-5-5 | resolved rate (%) | 3 | 16 (26.7%) | 37.5000 ± 0.0000 | 41.6667 ± 2.0833 |

Per-run scores: original 37.5, 37.5, 37.5; Harbor 43.75, 37.5, 43.75. The run ranges overlap, but only at 37.5. Thirteen of 16 tasks give the same number of passes on both sides; the other three differ in both directions (`case_0001`, `case_0028`, `case_0031`). Details and the rate-limit recovery of original run 2 are in `parity_experiment.json`.

Links: [original benchmark](https://github.com/mcp-repair/mcp-repair-bench), [fork with the original-side runner](https://github.com/XiangnanHe/mcp-repair-bench/tree/harbor-parity), [adapter PR](https://github.com/harbor-index/adapters/pull/120), [dataset PR](https://github.com/harbor-framework/harbor-datasets/pull/381). Parity results: [discussion on parity-experiments](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/397), with the files in a [mirror](https://huggingface.co/datasets/Shawn1230/mcp-repairbench-parity) because the shared repo is over the Hugging Face file limit.

Reproduction:

```bash
# Harbor side: generate the subset, then run it (repeat 3 times with -o jobs/parity-run{1,2,3})
cd src/mcp-repairbench
uv run mcp-repairbench --split parity --output-dir /tmp/mcprb_par16
harbor run -p /tmp/mcprb_par16 -a claude-code -m anthropic/claude-haiku-5-5 --ak version=2.1.353 -n 2 -o jobs/parity-run1

# Original side: fork of mcp-repair/mcp-repair-bench at v1.0.0, branch harbor-parity (needs an arm64 host)
git clone -b harbor-parity https://github.com/XiangnanHe/mcp-repair-bench && cd mcp-repair-bench
python3 scripts/parity_run.py run --tasks-dir /tmp/mcprb_par16 --out parity_out/run1 \
  --model claude-haiku-5-5 --claude-version 2.1.353
python3 scripts/parity_run.py summarize --out parity_out --glob 'run*'
```

Both sides need `ANTHROPIC_API_KEY` in the environment.

## Notes & Caveats

- Case 0052 (`case_0052_openai_assistant_module_name`): the upstream Dockerfile builds `FROM` a published arm64-only image rather than a base image. The adapter uses the default `python:3.12-slim` base with git, pytest and uv instead. The oracle passes on it, but the base differs from upstream.
- The agent's container includes a baseline git commit of the buggy tree so agents can use `git diff`; the upstream evaluator reads `MCP_BENCH_SOURCE.json`, not git state.
- Prompt: the instruction wraps the upstream agent-visible text with a short framing paragraph (repo location, fix in place). The original text is unchanged.
- Resource limits and timeouts (agent 1800 s, verifier 900 s, 2 CPUs, 4 GB) are adapter choices, not benchmark values.
- Case 0052 is also the case whose upstream buggy variant exits with code 1; per upstream's `docs/PRE_RELEASE_CASE_0052_CORRECTION.md` this is intended, and the release gate records the buggy variant failing and the fixed variant passing for all 60 cases. Because this adapter replaces its environment, I ran the `nop` agent on it as well: `nop` scores 0 on all 60 tasks, including this one, and the oracle scores 60/60.
- Verifier network: 58 of 60 cases run with `network_mode = "no-network"`. `case_0210_milvus_sse_port` (`uv sync --locked`) and `case_0211_neo4j_fakeredis_startup` (`uv pip install`) install packages at verification time, so their verifier keeps network access. Both verifier images pre-fill the uv cache at build time (best effort: a failed warm-up only leaves the cache cold) so a slow connection does not hit the evaluator's 240 s timeout. `case_0211` resolves unpinned transitive dependencies, so its verifier sets `UV_EXCLUDE_NEWER=2026-07-16T00:00:00Z` (the benchmark's release freeze). `case_0210` must not set it: with a timestamp cutoff uv ignores the lock file and `--locked` fails. The agent phase is restricted to LLM API hosts.
- The agent's `/workspace/repo` is handed to the verifier including its baseline `.git` directory. The upstream runner reads `MCP_BENCH_SOURCE.json` and only falls back to git metadata when that file is missing from the tree. Both archives of `case_0027_pip_system_certs_stdout` contain the file, yet in an early run the handed-over tree for that case lacked it and the runner called `git rev-parse`; I did not isolate the cause, and kept the `.git` handoff as a safeguard.
- The unpatched upstream Docker images are linux/arm64 only; this adapter instead rebuilds each environment from the upstream Dockerfile's base image and package steps, which are multi-arch.
- **Failure semantics.** Upstream defines success only as `run_case.py evaluate` exiting 0 ("exit status zero means the candidate satisfies the case oracle"); it does not separate a rejected repair from other nonzero exits. The adapter keeps that definition for everything that runs after the preflight checks: reward 1 when the evaluator exits 0 **and** its last JSON result confirms the expected behavior (`tests/check_result.py` checks `case_id`, `variant`, `reproduced_expected_behavior` and a non-empty `observation`), reward 0 otherwise. The extra check closes a false pass: a candidate that calls `SystemExit(0)` at import time ends the runner with status 0 before it prints a result. Failures the adapter can identify before the evaluator runs (no interpreter, missing runner or case files, missing `/workspace/repo`, runner import failure) write no reward, so the trial is an error and not a score. After the preflight, an evaluator that dies on a dependency or network problem is still scored 0. This can only affect cases that install dependencies at verification time (`case_0210_milvus_sse_port`, `case_0211_neo4j_fakeredis_startup`); neither is in the parity subset, and all 60 oracle runs and 60 `nop` runs finished without such failures.
- Stale files: verifier logs and the reward are written and collected inside the verifier sandbox; the artifact handoff carries only `/workspace/repo`, and `test.sh` deletes any pre-existing reward or evaluator output first, so a file planted by the agent cannot become the reward.
- Known limitation: upstream's evaluators import the candidate's code in the evaluator process. A candidate that deliberately forges a complete, well-formed result JSON and exits can still fool the exit-status-plus-result check; this is inherent to the benchmark's evaluator design and is not addressed here.
- Parity asymmetry: on the original side Claude Code ran in a container with unrestricted network and its WebSearch and WebFetch tools were available; on the Harbor side they cannot reach the web. None of the 48 recorded trajectories per side called either tool.

## Installation / Prerequisites

- Docker, Python 3.11+, `uv`, and the Harbor CLI (`uv tool install harbor`).
- Network access when building images (GitHub release download). The oracle itself applies a local patch and needs no network.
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
