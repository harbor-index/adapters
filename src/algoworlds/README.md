# AlgoWorlds → Harbor Adapter

## Overview

This adapter brings [AlgoWorlds](https://github.com/xzx34/AlgoWorlds) to Harbor. AlgoWorlds tests whether a model can gather information through costed query tools and turn it into a globally optimal decision. Each task is one *algorithmic world*: the agent explores a hidden instance through the world's tools within a cost budget, then submits one binding decision. The world is solved only if that decision is feasible and its objective equals the certified optimum.

- **Source:** [xzx34/AlgoWorlds](https://github.com/xzx34/AlgoWorlds), pinned at commit `79ecea5c68842fc4f9716e82b94081f87d278aba` (upstream `main` at the time of adaptation). Code is Apache-2.0; see upstream `LICENSE`, `DATA_LICENSE` and `NOTICE`.
- **Size:** **216 tasks**. Upstream releases 240 worlds: 10 task families × 4 workload levels (L1–L4) × 3 hidden instances × 2 tool interfaces (direct, mediated). The 24 worlds of the `evidence_joined_routing` family are excluded because they cannot be played at the pinned commit (see [Notes & Caveats](#notes--caveats)). That leaves 9 families × 24 worlds = 216 tasks.
- **Task naming:** `<family>-l<level>-instance-<n>-<interface>`, for example `fleet-dispatch-l2-instance-3-mediated`.
- **Main adaptation:** upstream drives a model through native function calling against an in-process `WorldSession`. Here, each world's tools are served over MCP from a separate container that runs upstream's own `WorldSession`, so any Harbor agent can play while the hidden instance never enters the agent's container. Prompts, tools, cost accounting and scoring are upstream's, unchanged.
- **Results:** oracle 216/216; parity on a 36-world subset matches (original 36.11 ± 1.61 vs Harbor 36.11 ± 1.61, overlapping run ranges); Claude Code, a standard CLI agent, solves 30/36 of the same subset.

## What is AlgoWorlds?

AlgoWorlds ([paper](https://arxiv.org/abs/2608.29397), [project page](https://xzx34.github.io/AlgoWorlds/)) evaluates whether language-model agents can acquire information through tools and turn it into globally optimal decisions. Each world hides a combinatorial optimization instance, such as transit routing, basket assembly, station siting, fleet dispatch or a migration portfolio. The model sees only a description of the world and a set of query tools, each with a cost. It must decide what to look up within its budget and then submit a single final decision. Under the **mediated** interface the same instance is reached through an extra indirection layer, so the model must also work out how to reach the data.

Upstream's runner (`algoworlds evaluate`) talks to the model through native function calling (OpenAI Responses, OpenAI-compatible Chat Completions, or Anthropic Messages) for up to 128 turns per world. The model cannot run code.

The official metric is **exact optimality**. A world scores 1 if and only if (1) the model made a structured final decision, (2) the task family's checker accepts it as feasible, and (3) its integer objective equals the certified optimum exactly. There is no tolerance. Missing, malformed, infeasible or suboptimal decisions score 0. An official upstream score requires one submission for each of the 240 worlds in a trial; the paper reports the mean and sample standard deviation across three trials.

## Adapter Features

- **Two containers per task.**
  - `main` is the agent's container. It holds no benchmark data.
  - `world-runtime` runs upstream's `WorldSession` for one world and exposes exactly that world's upstream tools over MCP (streamable HTTP, server name `world`). Tool names, descriptions and JSON schemas match upstream byte for byte. Calls run through upstream's `WorldSession.call`, so cost accounting, budget rejections and error payloads are upstream's own. Once a final decision is bound, further tool calls are refused, matching upstream's runner.
- **Prompt.** `instruction.md` contains upstream's rendered `environment.md` and `user_request.txt` for the world, byte-identical for all 216 tasks, inside a short neutral preamble that tells the agent to use the `world` MCP tools.
- **Grading the agent cannot touch.**
  - After the agent phase, a `[[verifier.collect]]` hook snapshots the world's result from a loopback-only endpoint inside `world-runtime`. The score is computed by upstream's `score_decision`.
  - The snapshot is graded in a separate verifier container (`environment_mode = "separate"`, built from `tests/`, no network).
  - Reward keys: `reward` = `exact_optimality` (0/1), plus `feasible` and `submitted` for diagnostics.
- **No benchmark identity or answers visible to the agent.**
  - No task file visible to the agent names the benchmark or contains an upstream id. The agent-reachable `/status` endpoint returns only `{"submitted": bool}`.
  - Agent egress is an **allowlist** by default: the world runtime and common model APIs (`api.anthropic.com`, `api.openai.com`, `generativelanguage.googleapis.com`, `openrouter.ai`). `github.com` is deliberately excluded, because the public AlgoWorlds release contains every hidden instance and certificate. To add a model endpoint, pass `--agent-allowed-hosts` when generating tasks, or `--allow-agent-host` / `extra_allowed_hosts` to `harbor run`.
- **Oracle.** Upstream ships certified optimal *values* but not optimal *decisions*, so `oracle/` reconstructs the decisions offline.
  - Per-family exact solvers in `oracle/solvers/` (CP-SAT, HiGHS, exact DPs). For `fleet_dispatch` the solver searches for an assignment that reaches the certificate's optimum instead of proving optimality itself.
  - Every decision is accepted by upstream's `score_decision` before it is stored.
  - `oracle/build_decisions.py --all --fresh` (dependencies pinned in `oracle/requirements.txt`) reproduces `oracle/decisions/` byte for byte.
  - `solution/solve.sh` submits the stored decision through the same MCP submit tool an agent uses.
- **Custom parity agent `algoworlds-llm-agent`** (`parity_agent/`).
  - Runs upstream's model loop unchanged: `algoworlds_providers.py` is upstream's `providers.py` vendored verbatim. The only change is that the session object is an MCP client to the task's `world-runtime` instead of an in-process `WorldSession`.
  - Takes the same model-profile fields as upstream's `--model-config` (`transport`, `api_base_url`, `api_key_env`, `max_output_tokens`, `reasoning_effort`, `temperature`), and installs the same SDK versions as the original side (`openai==2.54.0`, `anthropic==0.125.0`).
  - Like upstream, it reports a provider or runtime failure as an infrastructure error rather than a score.
- **Reproducibility.** Base images are pinned by digest and every Python dependency is pinned. Tested with Harbor 0.25.0.

## Generated Task Structure

```
algoworlds/
├── {task_id}/                        # e.g. station-siting-l1-instance-1-direct
│   ├── task.toml                     # Task config: allowlisted agent network, collect hook, separate verifier
│   ├── instruction.md                # Upstream environment.md + user_request.txt for this world
│   ├── environment/
│   │   ├── Dockerfile                # Agent container (main); no benchmark data
│   │   ├── docker-compose.yaml       # Adds the world-runtime service
│   │   └── runtime-server/
│   │       ├── Dockerfile            # Installs upstream AlgoWorlds at the pinned commit
│   │       ├── constraints.txt       # Pinned dependencies
│   │       ├── server.py             # MCP server around upstream WorldSession
│   │       ├── collect.py            # Snapshots the scored result after the agent phase
│   │       └── world.json            # Which world this task serves
│   ├── solution/
│   │   └── solve.sh                  # Submits the reconstructed optimal decision over MCP
│   └── tests/
│       ├── Dockerfile                # Verifier image (no network)
│       ├── test.sh                   # Writes reward.txt / reward.json (none if the result snapshot is missing)
│       └── verify.py                 # Reads the collected snapshot
```

Adapter code layout:

```
src/algoworlds/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_algoworlds.yaml               # Default job config (oracle)
├── run_algoworlds_parity.yaml        # Harbor side of the parity experiment
├── run_algoworlds_claude_code.yaml   # Claude Code standard-agent run
├── oracle/                           # Offline solvers and reconstructed decisions
├── parity/                           # Original-side scripts and result summarizer
├── parity_agent/                     # algoworlds-llm-agent
├── tests/
└── src/algoworlds/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    └── task-template/
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
# Oracle (reference solutions)
harbor run -d algoworlds/algoworlds

# A specific agent and model; add the model endpoint to the allowlist if it is not a default host
harbor run -d algoworlds/algoworlds -a <agent_name> -m "<model_name>"
```

The 36-world parity subset is requested under the `parity` tag; once published, run it with `harbor run -d algoworlds/algoworlds@parity`.

### Using Job Configurations

From the repository root, after generating the tasks (see [Usage](#usage-create-task-directories)):

```bash
# Default configuration (oracle)
harbor run -c src/algoworlds/run_algoworlds.yaml

# A local dataset path with a specific agent and model
harbor run -p datasets/algoworlds -a <agent_name> -m "<model_name>"

# Resume a previously started job
harbor job resume -p /path/to/jobs/directory
```

Results are written to `jobs/` (configurable via `jobs_dir`).

### Running Individual Trial

```bash
# Oracle on one task
harbor trial start -p datasets/algoworlds/<task_id>

# A specific agent and model on one task
harbor trial start -p datasets/algoworlds/<task_id> -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/algoworlds
uv sync
uv run algoworlds --output-dir ../../datasets/algoworlds
```

The adapter clones upstream at the pinned commit into `~/.cache` unless `--algoworlds-repo` points to an existing checkout at that commit.

Available flags:
- `--output-dir`: where to write tasks (default: `datasets/algoworlds` at the repository root).
- `--split full|parity`: all 216 tasks (default), or the 36-world parity subset.
- `--task-ids`: only generate these task IDs.
- `--limit`: only generate the first N tasks.
- `--overwrite`: overwrite existing task directories.
- `--algoworlds-repo`: an existing AlgoWorlds checkout at the pinned commit.
- `--agent-timeout-sec`: `[agent].timeout_sec` written into each `task.toml` (default 3600).
- `--agent-network allowlist|public|no-network`: agent egress policy (default `allowlist`).
- `--agent-allowed-hosts`: hosts reachable under `allowlist` (the world runtime is always added).

## Comparison with Original Benchmark (Parity)

AlgoWorlds' own runner is a function-calling model loop, not a CLI agent, so parity uses the custom `algoworlds-llm-agent` on the Harbor side (Scenario 3) against upstream's unmodified `algoworlds evaluate` on the original side. Full results are in [`parity_experiment.json`](parity_experiment.json).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| algoworlds-llm-agent@1.0 | deepseek-ai/deepseek-v4.1-flash-1017 | Exact optimality (%) | 3 | 36 (16.7% of 216) | 36.11 ± 1.61 | 36.11 ± 1.61 |

- Per-run scores. Original: 38.89, 36.11, 33.33. Harbor: 36.11, 38.89, 33.33. The run ranges overlap; pooled over the three runs both sides solved 39/108.
- Scores are mean ± sample SEM over runs. Each run is the exact-optimality percentage over the 36 worlds.
- **Subset:** hidden instance 1 of every family and workload level (9 × 4 = 36). The tool interface alternates by level (L1/L3 direct, L2/L4 mediated), so every family, level and interface is covered. Generate it with `--split parity`.
- **Model profile (both sides):** DeepSeek V4.1 Flash via an OpenAI-compatible endpoint (`openai_chat_completions` transport), `reasoning_effort=high`, `max_output_tokens=131072`, temperature unset, 128 turns, 1200 s per model request. The profile lives in `parity/model-config.json` (original side) and `run_algoworlds_parity.yaml` (Harbor side), and a unit test checks that the two agree.
- **Fidelity checks:**
  - Against a scripted local model server, both sides sent byte-identical model API requests (bodies and headers) over several turns.
  - Tool schemas and tool results match upstream byte for byte.
  - Harbor rewards were re-checked with upstream's `score_decision`.
  - Per-world agreement over all run pairs: original vs Harbor 93.2%, between original runs 92.6%, between Harbor runs 94.4%. The worlds where the sides differ go both ways.

### Standard CLI agent (Claude Code)

To show that the tasks work with an off-the-shelf agent and not only with the parity agent, Harbor's built-in `claude-code` agent ran once on the same 36-world subset. This is a generalization check, not parity: upstream has no CLI-agent mode, and unlike upstream's model loop Claude Code can also run code in its container, so its score is not comparable to the table above.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.340 | deepseek-ai/deepseek-v4.1-flash-1017 | Exact optimality (%) | 1 | 36 (16.7% of 216) | N/A | 83.33 (30/36) |

- The model was reached through the aiand gateway's Anthropic Messages endpoint (`ANTHROPIC_BASE_URL=https://api.aiand.com`, host added with `extra_allowed_hosts`), with the default 3600 s agent timeout; the full configuration is [`run_algoworlds_claude_code.yaml`](run_algoworlds_claude_code.yaml).
- Unsolved worlds: `authorization-planning` L2, `migration-portfolio` L2 and L4, `sequential-matching` L4, `series-portfolio` L1, `transit-routing` L2.
- Sixteen trials failed during agent setup (package downloads broke when the host went to sleep) before any model call; they were rerun and the failed attempts archived.
- Harbor 0.25.0. All 36 trials ran the same task build as the parity runs (matching task checksums). That build predates the current verifier, which differs only in writing no reward when the world result snapshot is missing; see the "Parity runs" note. This one-sided result is kept out of `parity_experiment.json`, which holds only paired original/Harbor experiments. Raw trials: [`claude_code/`](https://huggingface.co/datasets/zren0825/algoworlds-parity-experiments/tree/c79a3bac4b5334b17396f689738c4ac5b58f75f6/adapters/algoworlds/claude_code) in the parity bundle.

```bash
export ANTHROPIC_API_KEY=... ANTHROPIC_BASE_URL=https://api.aiand.com
harbor run -c src/algoworlds/run_algoworlds_claude_code.yaml --job-name algoworlds-claude-code
```

### Links

- Adapter PR: [harbor-index/adapters#65](https://github.com/harbor-index/adapters/pull/65)
- Dataset PR: [harbor-framework/harbor-datasets#364](https://github.com/harbor-framework/harbor-datasets/pull/364)
- Parity upload: [harborframework/parity-experiments#358](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/358). That repository is over Hugging Face's limit of 1,000,000 files per repository and rejects new files (HTTP 422), so the full bundle (parity runs on both sides, Claude Code, oracle) is hosted at a [pinned revision of zren0825/algoworlds-parity-experiments](https://huggingface.co/datasets/zren0825/algoworlds-parity-experiments/tree/c79a3bac4b5334b17396f689738c4ac5b58f75f6/adapters/algoworlds) and linked from #358.
- Oracle on the current task build (216/216, 0 errors): [`oracle/oracle-216-final`](https://huggingface.co/datasets/zren0825/algoworlds-parity-experiments/tree/df12a814811d4dc43aa92cbad3150425a2a3458e/adapters/algoworlds/oracle/oracle-216-final) in the same repository.

### Reproduction

Both sides read the API key from `AIAND_API_KEY`; change `api_base_url` / `base_url` and `api_key_env` in the two profile files to use another endpoint.

**Original side.** Use upstream [xzx34/AlgoWorlds](https://github.com/xzx34/AlgoWorlds) at `79ecea5c68842fc4f9716e82b94081f87d278aba`, unmodified; no fork is needed.

```bash
git clone https://github.com/xzx34/AlgoWorlds && git -C AlgoWorlds checkout 79ecea5c68842fc4f9716e82b94081f87d278aba
python3.12 -m venv .venv && . .venv/bin/activate
pip install -e AlgoWorlds openai==2.54.0 anthropic==0.125.0
export AIAND_API_KEY=...
# Run i: evaluates the 36 parity worlds with upstream `algoworlds evaluate`, then scores them per world
src/algoworlds/parity/run_original.sh AlgoWorlds src/algoworlds/parity/model-config.json results/original-run$i
```

Upstream's scorer only accepts complete 240-world trials, so `parity/score_original.py` (called by the script) scores each world with upstream's `score_decision` and writes `parity-score.json`.

**Harbor side.**

```bash
cd src/algoworlds && uv run algoworlds --split parity --output-dir ../../datasets/algoworlds-parity && cd ../..
export AIAND_API_KEY=...
PYTHONPATH=src/algoworlds/parity_agent harbor run -c src/algoworlds/run_algoworlds_parity.yaml --job-name algoworlds-parity-run$i
```

**Compare.**

```bash
python src/algoworlds/parity/summarize.py \
    --original results/original-run{1,2,3} \
    --harbor jobs/algoworlds-parity-run{1,2,3}
```

`summarize.py` prints each side's mean ± sample SEM and whether the run ranges overlap. Any run with an infrastructure error (crash, timeout, missing result) is reported as incomplete instead of being scored.

## Notes & Caveats

- **Benchmark bug: `evidence_joined_routing` excluded (24 worlds).**
  - At the pinned commit, `benchmark/cores/case_20_evidence_join/api.py:182` imports `canonical_source_documents` from `checker.py`, which does not define it.
  - All information tools of this family (`read_tariff_card`, `read_manifest_stage`, `read_exceptions_stage` and the stage/window readers) raise an `ImportError` that upstream does not catch. Upstream's own `algoworlds evaluate` crashes on these worlds, and no agent can play them. The oracle still passes, because it only submits.
  - Reported upstream: [xzx34/AlgoWorlds#20](https://github.com/xzx34/AlgoWorlds/issues/20). The exclusion was decided on this defect, not on scores. If upstream publishes a fix, the pin will move and the family will be restored. Its oracle decisions and solver (`oracle/decisions/evidence_joined_routing.json`, `oracle/solvers/evidence_joined_routing.py`) are kept for that, and a unit test checks that the oracle covers all 240 upstream worlds; the generator only skips the family.
- **Deviation: `max_output_tokens=131072` in parity (both sides).** Upstream's default is 16384. With DeepSeek V4.1 Flash in thinking mode at high effort, that limit cut the reasoning off mid-solve (`finish_reason=length` with no tool call), which upstream records as no final decision, so almost no world got a submission. Single solving turns were measured at up to ~62k output tokens. Both sides use the same raised limit.
- **Parity on a subset.** Three runs per side over all 216 tasks were too expensive, so parity uses the 36-world subset described above.
- **Parity runs.** Development runs (sanity checks, runs at upstream's 16384-token default, and every run made before the MCP keep-alive fix) are not reported. Sanity checks and single full runs on both sides came first, during development. The reported results are one complete set of three runs per side on the final adapter version, run back to back on both sides at the same time, with no run dropped or repeated and no infrastructure errors. Following upstream's rule, an infrastructure error is not a score of 0 but a world to rerun. In Harbor, a world runtime failure leaves no reward file (Harbor records `RewardFileNotFoundError`), and a parity-agent provider or runtime failure is raised as `ApiError`. Harbor marks both trials as errors without a valid reward; from Harbor 0.27 they are also left out of the job's metrics (Harbor 0.25 still averages them in as 0). `summarize.py` also reports any such trial as incomplete. The reported runs used a task build that wrote a 0 when the result snapshot was missing; the current build writes no reward in that case. That path never ran in any reported trial (every trial had a snapshot), so the results are unchanged.
- **MCP keep-alive.** The world runtime never closes idle agent connections. With uvicorn's default 5 s keep-alive, a connection closed just as the client reused it through Harbor's allowlist egress proxy left the MCP request hanging until the client's 600 s limit (reproduced through Harbor's egress sidecar: 1 hang in 320 calls with the default, 0 in 1024 with the setting). See `runtime-server/server.py`.
- **Prompt for CLI agents.** Upstream sends `environment.md` as the system prompt and `user_request.txt` as the first user message. A Harbor task has one instruction, so `instruction.md` joins the two inside a short neutral preamble that points the agent at the `world` MCP tools. The parity agent removes the preamble and restores upstream's system/user split, so the parity model sees upstream's exact messages.
- **Agent timeout.** Upstream has no wall-clock limit per world. Generated tasks default to a 3600 s agent timeout; the parity config raises it to 12 h so that no trial is cut short. Harbor itself counts an agent timeout as a valid score (the agent ran out of budget), but `summarize.py` treats a timed-out parity trial as an infrastructure error and reports the run as incomplete.
- **Network.** The default allowlist is required for a fair evaluation: the public AlgoWorlds release, including every hidden instance and certificate, is on GitHub. Prefer adding a specific model host over switching to `--agent-network public`.
- **Oracle for `fleet_dispatch`** reaches the certified optimum by search rather than by an independent optimality proof. The certificate itself comes from upstream.

## Installation / Prerequisites

- Docker, installed and running.
- Harbor (`uv tool install harbor`). Experiments used Harbor 0.25.0.
- Python 3.12 and [uv](https://docs.astral.sh/uv/) for the adapter:
  ```bash
  cd src/algoworlds
  uv sync
  ```
- Network access to GitHub while generating tasks and building images (to fetch upstream at the pinned commit).
- An API key for the model you evaluate. Add its host to the allowlist if it is not one of the defaults.
- Original-side parity only: an AlgoWorlds checkout at the pinned commit and `openai==2.54.0`, `anthropic==0.125.0` in the same environment (`run_original.sh` checks both).

## Troubleshooting

- **The agent cannot reach GitHub or other sites.** This is intended; see the network caveat. Add only the hosts you need with `--agent-allowed-hosts` or `extra_allowed_hosts`.
- **The model API is unreachable from the agent.** Its host is not on the allowlist. For the parity config, `api.aiand.com` is added through `extra_allowed_hosts` in `run_algoworlds_parity.yaml`.
- **A trial ends with `infrastructure_error` in `agent/algoworlds-llm-agent-summary.json`.** The model provider or the runtime failed, so the trial is not a valid score. Harbor records it as `ApiError`, a trial without a valid reward (left out of the job's metrics from Harbor 0.27). Rerun only that world; `summarize.py` flags such runs as incomplete.
- **The original-side script exits with code 1.** A world was blocked or crashed. Archive the run's `worlds/` directory before resuming, then rerun.
- **Long runs.** A full parity run takes roughly 1–2 hours per side at 4 concurrent trials. Keep the host awake (for example `caffeinate -i` on macOS), since sleep breaks in-flight model requests.
- **Docker disk usage.** Each task builds two images; remove old ones with `docker image prune` between large runs.

## Citation

```bibtex
@misc{xu2026algoworldsbenchmarkingtooluse,
  title         = {AlgoWorlds: Benchmarking Tool Use for Global Optimization in Algorithmic Worlds},
  author        = {Zixiang Xu and Jiaan Wang and Fandong Meng},
  year          = {2026},
  eprint        = {2608.29397},
  archivePrefix = {arXiv},
  primaryClass  = {cs.CL},
  url           = {https://arxiv.org/abs/2608.29397}
}
```

## Authors & Contributions

This adapter is developed and maintained by Zhengshuang Ren (zhengshuangren@gmail.com).

**Issues and Contributions:**
- Submit issues and pull requests to [harbor-framework/adapters](https://github.com/harbor-framework/adapters).
- Upstream benchmark issues belong in [xzx34/AlgoWorlds](https://github.com/xzx34/AlgoWorlds/issues).

## Acknowledgement

Thanks to the AlgoWorlds authors for releasing the benchmark, its certificates and its public runner.
