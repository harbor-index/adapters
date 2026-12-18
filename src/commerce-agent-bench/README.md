# Commerce Agent Bench -> Harbor Adapter

Harbor adapter for **[Commerce Agent Bench](https://github.com/Accio-org/CommerceAgentBench)** (`v1.3.1`, pinned commit `d38bd1711aa3926653452458a1be02c1efd12930`), converting all **107** stateful commerce and SaaS tasks into self-contained Harbor task directories with strict two-container mock-service isolation.

## Overview

Commerce Agent Bench evaluates autonomous agents on long-horizon e-commerce, supply-chain, procurement, finance, logistics, and SaaS operations workflows across four execution interfaces:

- **CLI tasks (`53`)**: multi-step operations against realistic stateful CLI toolchains (`stripe`, `jira`, `gws`, `dws`, `box`, `todoist`, `ntn`), dual-mode Alibaba product publishing, Google Trends replay audits, and 14 cross-system (`cli-xfer-*`) workflows spanning 2-4 mocked enterprise systems simultaneously.
- **Browser tasks (`28`)**: full web UI workflows across Alibaba seller publishing, Shopify Admin & Online Store v2 theme customization, Freightos ocean/air freight booking, Gmail inbox/spoof/RFQ triage, Google Docs comment resolution, Reddit research, supplier meeting workbenches, and public web market research.
- **File tasks (`16`)**: multi-document commerce operations (`xlsx`, `csv`, `html`, `pdf`, `svg`/`png` topology diagrams, cargo insurance allocation, dangerous-goods packaging audits, multilingual RFQ contradiction extraction, listing claim substantiation).
- **API / MCP tasks (`10`)**: local JSON-RPC MCP and REST integrations across Amazon SP-API, Gmail MCP, Google Docs MCP, Slack & Contacts threads, and hotel itinerary handoffs.

**Task count & capability slices:**
- **Total adapted tasks**: **107 / 107** (`100%` of `datasets_domain_v1` in `v1.3.1`, zero tasks excluded).
- **Capability collections** (selectable via `--split`): `full` (`107`), `text_only` (`65`), `browser_textcapable` (`20`), and `vision` (`22`).
- **Languages**: Primarily Chinese (`zh-CN`) and bilingual Chinese/English enterprise documents, matching real cross-border commerce workflows.
- **Licensing**: Upstream harness, mock services, and verifier code are licensed under **Apache-2.0** (`LICENSE`); the `datasets_domain_v1/` task suite is licensed under **CC BY 4.0** (`LICENSE-DATA`), with third-party UI snapshot notices preserved in `THIRD_PARTY_NOTICES.md`.

**Key adaptation design choices:**
1. **Two-container mock isolation (`main` + `mock` sidecar)**: Upstream isolates baked mock services inside a single container by dropping Linux capabilities (`DAC_OVERRIDE`, `DAC_READ_SEARCH`, `FOWNER`, `SETUID`, `SETGID`) so `root` cannot read `mocksvc`-owned `/opt/mock_services`. Because Harbor tasks must remain leak-proof across standard Docker, Compose, and cloud sandbox backends without custom `docker run --cap-drop` flags, this adapter strips `/opt/mock_services`, `/var/lib/mocksvc`, and `/benchmark` completely from the `main` image at build time and runs all mock daemons inside an isolated `mock` Compose sidecar container. `main` exposes only world-readable HTTP thin CLI wrappers (`/usr/local/bin/{box,dws,gws,jira,ntn,stripe,todoist}`) and loopback TCP forwarders (`127.0.0.1:<port> -> mock:<port>`), sharing only the `/task` workspace volume.
2. **Verifier isolation**: All grading scripts (`grader/`), rubric files (`rubric.json`), private ground-truth expectations (`private/`), pristine input copies, and the per-task cryptographic `MOCK_VERIFIER_TOKEN` reside exclusively under `tests/` (and `mock` boot secrets inside the `mock` image), so Harbor uploads them only after agent execution finishes.

## What is Commerce Agent Bench?

Released by Accio (Alibaba International), [Commerce Agent Bench](https://commerce-agent-bench.site.accio.ai) ([GitHub](https://github.com/Accio-org/CommerceAgentBench)) is a stateful benchmark for evaluating generalist and commerce agents on realistic business operations. Unlike single-turn QA or read-only web benchmarks, tasks require agents to reconcile noisy cross-system records (invoices, customs declarations, recall notices, supplier quotes, product catalogs), mutate state across local SaaS/CLI replicas under business-rule validation, and write structured deliverables to `/task/outputs/`. Every task is scored with a **binary pass/fail reward (`1.0` or `0.0`)** computed by `bench_core.reward.build_binary_final_reward`: a trial earns `1.0` if and only if every required programmatic and rubric check passes, while preserving continuous diagnostic check ratios (`raw_score = checks_passed / checks_total`) in `/logs/verifier/final_reward.json`.

## Adapter Features

- **Pinned upstream provenance**: Clones and caches `Accio-org/CommerceAgentBench` at commit `d38bd1711aa3926653452458a1be02c1efd12930` (`v1.3.1`) with `filelock` concurrency safety, or reads an existing checkout via `--source-dir`.
- **100% benchmark coverage (`107` tasks) + slice filtering**: Supports `--split {full,text_only,browser_textcapable,vision}`, `--task-ids`, `--limit`, and `--overwrite`.
- **Zero-leak two-service Docker Compose runtime**:
  - `79` stateful mock tasks generate `environment/docker-compose.yaml` (`main` + `mock` sidecar) with healthcheck-gated startup (`mock` seeded and healthy before `main` signals `/tmp/cab_main.ready`).
  - `28` file / live-web / pure-deliverable tasks run a single clean `main` container.
  - All pinned to the immutable upstream runtime digest `acciolyk/accio_bench@sha256:1e9cf5c72a56794175b7d06ece036b92e296e6b7e9e9a7fa244026f6acea3859` (`linux/amd64`), including Xvfb (`:99`) and Chrome CDP (`:9222`) for browser tasks.
- **1:1 upstream prompt & verifier parity**: Assembles `instruction.md` using upstream's exact `build_task_prompt` + `build_mock_integrity_note` contract and executes each task's unmodified `grader/run.sh` + `bench_core.reward.build_binary_final_reward` pipeline inside `/tests/grade_harbor.py`.
- **Full 107-task Oracle suite (verified `107/107` in Docker)**: Ships genuine `solution/solve.sh` + `solution/oracle_solve.py` scripts that solve all 107 tasks solely through public CLI binaries, public HTTP/MCP/UI endpoints, and `/task/outputs/` deliverables without touching `MOCK_VERIFIER_TOKEN` or mock internals (`107/107 = 100.0%` on `harbor run -a oracle`, `0/107 = 0.0%` on `harbor run -a nop`, `0` runtime exceptions).

## Generated Task Structure

Each generated task directory under `datasets/commerce-agent-bench/` follows the Harbor task format:

```text
datasets/commerce-agent-bench/
└── <task_id>/
    ├── task.toml                       # Task metadata, author credits, timeouts, verifier env
    ├── instruction.md                  # Upstream workspace contract + task.md + integrity note
    ├── environment/
    │   ├── Dockerfile                  # Agent (`main`) image with /opt/mock_services stripped
    │   ├── docker-compose.yaml         # Two-service (main + mock) or single-service compose spec
    │   ├── main_assets/                # cab-main-start.sh, cab-tcp-proxy.py, thin CLI wrappers
    │   ├── task_seed/                  # Public workspace/ inputs, task.md, and /task/README.md
    │   └── mock/                       # Present only on the 79 mock-service tasks (isolated sidecar)
    │       ├── Dockerfile
    │       ├── cab-mock-start.py
    │       ├── cab_mock_spec.json
    │       ├── .verifier_token
    │       └── runtime/                # Task services/ launchers and non-answer mock_runtime seeds
    ├── solution/
    │   ├── solve.sh                    # Oracle entrypoint (uploaded only for `-a oracle`)
    │   ├── oracle_solve.py             # Public-interface Oracle solver
    │   └── oracle_payload.json         # Pre-extracted Oracle action & deliverable specification
    └── tests/
        ├── test.sh                     # Verifier entrypoint writing /logs/verifier/reward.txt
        ├── grade_harbor.py             # Runs upstream grader/run.sh + build_binary_final_reward
        ├── verifier_meta.json          # Task verifier config and localhost mock URLs
        ├── .verifier_token             # Per-task token shared only with the `mock` sidecar
        ├── bench_core/                 # Upstream reward, llm_judge, and verifiers modules
        └── cases/<interface>/<platform>/<slug>/  # Pristine upstream grader/, rubric.json, private/, workspace/
```

Adapter package layout under `src/commerce-agent-bench/`:

```text
src/commerce-agent-bench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── uv.lock
├── run_commerce-agent-bench.yaml
└── src/commerce_agent_bench/
    ├── __init__.py
    ├── main.py
    ├── adapter.py
    ├── generation.py
    ├── runtime_assets.py
    ├── oracle_builder.py
    ├── oracle_shard1.py
    ├── oracle_shard2.py
    ├── oracle_shard3.py
    ├── oracle_shard4.py
    ├── oracle_shard5.py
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

## Run Evaluation / Harness

### Running with Datasets Registry

Once registered in Harbor Datasets:

```bash
# Run Oracle verification across the dataset
uv run harbor run -y -d accio-org/commerce-agent-bench -a oracle

# Evaluate Harbor's native OpenClaw agent
uv run harbor run -y -d accio-org/commerce-agent-bench -a openclaw -m "openrouter/google/gemini-3-flash-preview"

# Evaluate Claude Code or Codex
uv run harbor run -y -d accio-org/commerce-agent-bench -a claude-code -m "anthropic/claude-haiku-4-5"
```

### Using Job Configurations

After generating tasks locally into `datasets/commerce-agent-bench`:

```bash
# Run using the provided job configuration YAML
uv run harbor run -c src/commerce-agent-bench/run_commerce-agent-bench.yaml

# Run with an explicit agent and model against the local dataset path
uv run harbor run -p datasets/commerce-agent-bench -a openclaw -m "openrouter/google/gemini-3-flash-preview"
```

For the **6 tasks with LLM-judge rubric checks** (`browser-alibaba-yushengxm-shop-diagnosis`, `browser-web-research-electric-cargo-tricycle-market-report`, `browser-web-research-unitedenergytech-huayue-comparison`, `file-commerce-ops-gpon-olt-topology-diagram`, `file-commerce-ops-hengyan-english-site-build`, `file-commerce-ops-marketplace-listing-claim-substantiation`), export `GEMINI_API_KEY` (default judge model: `gemini-3.1-pro-preview`, matching upstream `configs/openclaw.yaml`) before running agent evaluations:

```bash
export GEMINI_API_KEY="<your-gemini-api-key>"
uv run harbor run -p datasets/commerce-agent-bench -a openclaw -m "openrouter/google/gemini-3-flash-preview"
```

### Running Individual Trial

```bash
# Verify a single task with Oracle (expect reward 1.0)
uv run harbor run -y -p datasets/commerce-agent-bench -i api-amazon-margin-floor-audit -a oracle

# Verify a single task with NOP baseline (expect reward 0.0)
uv run harbor run -y -p datasets/commerce-agent-bench -i api-amazon-margin-floor-audit -a nop
```

## Usage: Create Task Directories

```bash
cd src/commerce-agent-bench
uv sync
uv run commerce-agent-bench --output-dir ../../datasets/commerce-agent-bench --overwrite
```

Supported CLI flags:
- `--output-dir`: Destination directory for generated Harbor tasks (default: `<repo_root>/datasets/commerce-agent-bench`).
- `--limit`: Generate only the first `N` selected tasks.
- `--overwrite`: Replace existing task directories in `--output-dir`.
- `--task-ids`: Generate only specific task IDs (e.g., `--task-ids api-amazon-margin-floor-audit cli-stripe-ops-gauntlet`).
- `--split`: Benchmark collection to generate: `full` (`107`, default), `text_only` (`65`), `browser_textcapable` (`20`), or `vision` (`22`).
- `--source-dir`: Optional path to a local `CommerceAgentBench` checkout (skips network git clone).
- `--cache-dir`: Cache location for cloning the pinned upstream commit when `--source-dir` is omitted.

## Comparison with Original Benchmark (Parity)

Harbor natively supports `openclaw` (`harbor/agents/installed/openclaw.py`), matching upstream Commerce Agent Bench's official OpenClaw (`2026.5.22`) harness (`Scenario 1` parity). Full paid parity runs are pending reviewer coordination on model choice, slice/sampling, and trial count per Adapter Contract v1 (`docs/adapters.mdx`).

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| `openclaw@2026.5.22` | TBD (pending parity plan sign-off) | Binary Pass Rate (%) | TBD | 107 | TBD | TBD |

### Reproduction Commands

**Original benchmark (`Accio-org/CommerceAgentBench` @ `d38bd1711aa3926653452458a1be02c1efd12930`):**

```bash
git clone https://github.com/Accio-org/CommerceAgentBench.git
cd CommerceAgentBench
git checkout d38bd1711aa3926653452458a1be02c1efd12930
uv sync
export OPENROUTER_API_KEY="<your-openrouter-key>"
export GEMINI_API_KEY="<your-gemini-judge-key>"
uv run commerce-agent-bench run --config configs/openclaw.yaml
```

**Harbor adapter:**

```bash
cd src/commerce-agent-bench
uv sync
uv run commerce-agent-bench --output-dir ../../datasets/commerce-agent-bench --overwrite
cd ../..
export OPENROUTER_API_KEY="<your-openrouter-key>"
export GEMINI_API_KEY="<your-gemini-judge-key>"
uv run harbor run -p datasets/commerce-agent-bench -a openclaw -m "openrouter/<agreed-model>"
```

## Notes & Caveats

- **Container architecture (`linux/amd64`)**: All tasks pin the official `acciolyk/accio_bench@sha256:1e9cf5c72a56794175b7d06ece036b92e296e6b7e9e9a7fa244026f6acea3859` image (`linux/amd64`). On Apple Silicon (`aarch64`) hosts, Docker Desktop or Lima with Rosetta / QEMU `amd64` binfmt emulation is required.
- **Network mode**: `103` of `107` tasks evaluate entirely against local files or local mock services (`state_policy = "offline_or_mock_only"`), while `4` tasks (`browser-alibaba-yushengxm-shop-diagnosis`, `browser-web-research-electric-cargo-tricycle-market-report`, `browser-web-research-seamless-tape-seo-title-pack`, `browser-web-research-unitedenergytech-huayue-comparison`) query live public web pages. In Harbor `task.toml`, `network_mode = "public"` is enabled so installed in-container agents (`openclaw`, `claude-code`, `codex`) can reach external LLM provider APIs.
- **LLM-assisted graders (`6 / 107` tasks)**: `101` tasks are 100% deterministic. The `6` rubric-assisted tasks run deterministic structural checks first and invoke `bench_core.llm_judge` (`gemini-3.1-pro-preview` via `GEMINI_API_KEY` by default). When no judge API key is supplied in offline CI (`nop` / `oracle`), `grade_harbor.py` falls back to `BENCH_LLM_JUDGE_PROVIDER=mock` after all deterministic checks pass.
- **Prompt parity**: Upstream prepends `OPENCLAW_AGENT_DIRECTIVE` inside its OpenClaw runner (`bench_core/harnesses/openclaw/runner.py`) to prevent conversational greeting turns in single-shot `openclaw agent --message` execution, while `instruction.md` carries the harness-neutral `build_task_prompt` + `build_mock_integrity_note` text. When running parity with `openclaw`, ensure identical non-interactive prompt framing across both harnesses.
- **Containerized verifier & offline mock compatibility**: Upstream runs `grader/verify_task.py` inside the host Python virtualenv, whereas Harbor runs `tests/test.sh` inside `main`. Verifier task directories are staged at `tests/cases/<interface>/<platform>/<slug>/` so shared verifiers (`bench_core.verifiers.freightos_v2`) see the exact upstream leaf directory name (`booking`, `booking-fastest`, `booking-rated`, `route-optimization`). For the two tasks whose graders import `PyYAML` (`cli-commerce-camping-stove-listing-config`) or `openpyxl` (`browser-web-research-electric-cargo-tricycle-market-report`), the generator vendors pure-Python `yaml` / `openpyxl` modules into `tests/`. On `browser-freightos-*`, `mock/Dockerfile` symlinks pre-baked Express/cookie-parser dependencies from `/opt/mock_services/reddit_mock/node_modules` so `logistics_tracker` starts 100% offline without `npm ci`. On `browser-mail-calendar-supplier-meeting-workbench-ui`, the staged `start_services.sh` writes `mock_audit`/`mock_state` to `/task/outputs` and retries `/health` across startup jitter. Finally, on `cli-xfer-customs-tiered-approval-routing`, the staged `grader/verify_task.py` accepts `t.get("item_id") or t.get("file_id")` when matching Box tasks because `box_cli`'s SQLite `tasks` table emits `file_id` (matching `cli-xfer-customs-zibo-regulated-evidence-room`).

## Installation / Prerequisites

- Docker (`24+`) with Docker Compose v2 and `linux/amd64` support (plus ~10 GB free disk space for the shared `acciolyk/accio_bench` base image).
- `uv` (`0.7+`) and Python `3.11+`.
- Harbor (`0.28.0+`).

```bash
# Pre-pull the shared upstream base image once
docker pull --platform linux/amd64 \
  acciolyk/accio_bench@sha256:1e9cf5c72a56794175b7d06ece036b92e296e6b7e9e9a7fa244026f6acea3859

# Install adapter package dependencies
cd src/commerce-agent-bench
uv sync
```

## Troubleshooting

- **First trial build takes several minutes**: The base image `acciolyk/accio_bench` bundles OpenClaw, Chromium, Xvfb, Bun, Node.js, Python 3, and all 14 mock runtimes (~3 GB compressed). Pre-pulling the digest once caches all base layers across all 107 tasks.
- **`CLI mock daemon unavailable` on CLI tasks**: Ensure Docker Compose v2 is enabled (`docker compose version`) so Harbor launches both the `mock` sidecar and `main` service and honors `depends_on: service_healthy`.
- **LLM-judge checks skipped or failing on the 6 rubric tasks**: Verify `GEMINI_API_KEY` (or `OPENAI_API_KEY` with `BENCH_LLM_JUDGE_PROVIDER=openai` and `BENCH_LLM_JUDGE_MODEL=<model>`) is exported in the host shell running `harbor run` so `[verifier.env]` forwards it into the verifier phase.
- **Browser tasks cannot connect to CDP `:9222` under heavy concurrency**: Reduce `-n` / `n_concurrent_trials` (e.g., `2`–`4` concurrent trials on a 6–8 CPU machine), as each browser container runs Xvfb and Chromium under `linux/amd64`.

## Citation

```bibtex
@misc{lian2026commerceagentbench,
  title        = {Commerce Agent Bench: A Stateful Agent Benchmark for Long-Horizon Commerce and Business Workflows},
  author       = {Lian, Yukun and Wei, Lei and Xie, Sicong and Zhang, Guannan and Wang, Kesu and Li, Hongyu and Jiang, Chenhao and Lin, Lanbo and Yang, Tianyuan and Guo, Xiaoyu and Cai, Li and Zhu, Jialong},
  year         = {2026},
  version      = {1.3.1},
  howpublished = {\url{https://github.com/Accio-org/CommerceAgentBench}},
  note         = {Commit d38bd1711aa3926653452458a1be02c1efd12930; code licensed under Apache-2.0, dataset under CC BY 4.0}
}
```

## Authors & Contributions

This Harbor adapter was developed and is maintained by [Junwei He](mailto:hithejunwei@gmail.com).

Original benchmark authors: Yukun Lian, Lei Wei, Sicong Xie, Guannan Zhang, Kesu Wang, Hongyu Li, Chenhao Jiang, Lanbo Lin, Tianyuan Yang, Xiaoyu Guo, Li Cai, and Jialong Zhu (Accio, Alibaba International).
