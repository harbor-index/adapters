# Commerce Agent Bench -> Harbor Adapter

Harbor adapter for **[Commerce Agent Bench](https://github.com/Accio-org/CommerceAgentBench)** (`v1.3.1`, pinned commit `d38bd1711aa3926653452458a1be02c1efd12930`), converting all **107** stateful commerce and SaaS tasks into self-contained Harbor task directories with strict three-boundary isolation (`main` agent container, `mock` sidecar container, and separate `verifier` container).

## Overview

Commerce Agent Bench evaluates autonomous agents on long-horizon e-commerce, supply-chain, procurement, finance, logistics, and SaaS operations workflows across **29 `<interface>/<platform>` task groups** spanning **24 distinct platforms** and four execution interfaces:

- **CLI tasks (`53` total — `51` mock, `2` non-mock)**: multi-step operations against realistic stateful CLI toolchains (`stripe`, `jira`, `gws`, `dws`, `box`, `todoist`, `ntn`), dual-mode Alibaba product publishing, Google Trends replay audits, and 14 cross-system (`cli-xfer-*`) workflows spanning 2–4 mocked enterprise systems simultaneously.
- **Browser tasks (`28` total — `24` mock, `4` live-web non-mock)**: full web UI workflows across Alibaba seller publishing (`6` mock) and shop diagnosis (`1` live-web), Shopify Admin (`2` mock) & Online Store v2 theme customization (`1` mock; declares `runtime_mocks = ["shopify_online_store_v2"]` with `mock_services = false`), Freightos ocean/air freight booking (`4` mock), Gmail inbox/spoof/RFQ triage (`7` mock), Google Docs comment resolution (`2` mock), Reddit research (`1` mock), supplier meeting workbenches (`1` mock), and public web market research (`3` live-web).
- **File tasks (`16` total — `0` mock, `16` non-mock)**: multi-document commerce operations (`xlsx`, `csv`, `html`, `pdf`, `svg`/`png` topology diagrams, cargo insurance allocation, dangerous-goods packaging audits, multilingual RFQ contradiction extraction, listing claim substantiation).
- **API / MCP tasks (`10` total — `10` mock, `0` non-mock)**: local JSON-RPC MCP and REST integrations across Amazon SP-API, Gmail MCP, Google Docs MCP, Slack & Contacts threads, and hotel itinerary handoffs.

**Task count & capability slices:**
- **Total adapted tasks**: **107 / 107** (`100%` of `datasets_domain_v1` in `v1.3.1`, zero tasks excluded): **`85` stateful mock-service tasks** and **`22` non-mock tasks**.
- **Capability collections** (selectable via `--split`): `full` (`107`), `text_only` (`65`), `browser_textcapable` (`20`), and `vision` (`22`).
- **Languages**: Primarily Chinese (`zh-CN`) and bilingual Chinese/English enterprise documents, matching real cross-border commerce workflows.
- **Licensing**: Upstream harness, mock services, and verifier code are licensed under **Apache-2.0** (`LICENSE`); the `datasets_domain_v1/` task suite is licensed under **CC BY 4.0** (`LICENSE-DATA`), with third-party UI snapshot notices preserved in `THIRD_PARTY_NOTICES.md`.

**Key adaptation design choices:**
1. **Two-container runtime mock isolation (`main` + `mock` sidecar)**: Upstream isolates baked mock services inside a single container by dropping Linux capabilities (`DAC_OVERRIDE`, `DAC_READ_SEARCH`, `FOWNER`, `SETUID`, `SETGID`). To remain leak-proof across standard Docker, Compose, and cloud sandbox backends without custom `--cap-drop` flags, this adapter strips `/opt/mock_services`, `/var/lib/mocksvc`, and `/benchmark` completely from the `main` image at build time and runs all mock daemons inside an isolated `mock` Compose sidecar container (`user: mocksvc`). `main` exposes only neutral world-readable HTTP thin CLI wrappers (`/usr/local/bin/{box,dws,gws,jira,ntn,stripe,todoist}`) and loopback TCP forwarders (`127.0.0.1:<port> -> mock:<port>`).
2. **Sidecar-only `mock_audit` / `mock_state` & separate verifier (`[verifier] environment_mode = "separate"`)**:
   - Mock services write `mock_audit/*.json` and `mock_state/*` exclusively inside the `mock` sidecar at `/var/lib/mocksvc/mock_outputs` (never to the agent-writable `/task/outputs` volume).
   - After `main` stops, Harbor executes `[[verifier.collect]]` (`service = "mock"`, `cab-mock-collect.py`) inside `mock` to capture authenticated HTTP state/audit snapshots across all mock ports alongside `/var/lib/mocksvc/mock_outputs`, and collects both `/task/outputs` (from `main`) and `/var/lib/mocksvc/verifier_collect` (from `mock`) via root-level `[[artifacts]]`.
   - Grading runs inside an isolated separate verifier container (`tests/Dockerfile`), which deletes any untrusted `/task/outputs/mock_audit` or `/task/outputs/mock_state` written by `main`, overlays the sidecar-collected `mock_outputs`, and serves the sidecar-collected HTTP snapshot on `127.0.0.1:<port>` for unmodified upstream `grader/run.sh` scripts. Root inside `main` cannot poison `/tests`, forge `mock_audit/*.json`, or intercept verifier loopback traffic.
3. **Egress & verifier network isolation**:
   - `[verifier] network_mode = "no-network"` (plus `[verifier.environment] network_mode = "no-network"`) on all **`101` deterministic tasks**; `"public"` only on the **`6` LLM-judge tasks**.
   - `[agent] network_mode = "allowlist"` on all **`103` offline/mock tasks**, restricting agent-phase egress to LLM provider API endpoints (`openrouter.ai`, `*.openrouter.ai`, `api.openai.com`, `api.anthropic.com`, `generativelanguage.googleapis.com`, `api.deepseek.com`, `dashscope.aliyuncs.com`) and blocking `github.com` (which hosts `Accio-org/CommerceAgentBench`). Only the **`4` live-web research tasks** set `[agent] network_mode = "public"`.

## What is Commerce Agent Bench?

Released by Accio (Alibaba International), [Commerce Agent Bench](https://commerce-agent-bench.site.accio.ai) ([GitHub](https://github.com/Accio-org/CommerceAgentBench)) is a stateful benchmark for evaluating generalist and commerce agents on realistic business operations. Tasks require agents to reconcile noisy cross-system records (invoices, customs declarations, recall notices, supplier quotes, product catalogs), mutate state across local SaaS/CLI replicas under business-rule validation, and write structured deliverables to `/task/outputs/`. Every task is scored with a **binary pass/fail reward (`1.0` or `0.0`)** computed by `bench_core.reward.build_binary_final_reward`: a trial earns `1.0` if and only if every required programmatic and rubric check passes, while preserving continuous diagnostic check ratios (`raw_score = checks_passed / checks_total`) in `/logs/verifier/final_reward.json`.

## Adapter Features

- **Pinned upstream provenance**: Clones and caches `Accio-org/CommerceAgentBench` at commit `d38bd1711aa3926653452458a1be02c1efd12930` (`v1.3.1`) with `filelock` concurrency safety, or reads an existing checkout via `--source-dir`.
- **100% benchmark coverage (`107` tasks) + slice filtering**: Supports `--split {full,text_only,browser_textcapable,vision}`, `--task-ids`, `--limit`, and `--overwrite`, preserving exact 1:1 upstream `agent.timeout_sec` and `verifier.timeout_sec` values (including `60s` on 13 tasks and `90s` on 1 task).
- **Three-boundary container runtime**:
  - `85` stateful mock tasks generate `environment/docker-compose.yaml` (`main` + `mock` sidecar) with healthcheck-gated startup plus `tests/Dockerfile` for separate verification.
  - `22` file / live-web / pure-deliverable tasks run a single clean `main` container plus `tests/Dockerfile` for separate verification.
  - All pinned to `acciolyk/accio_bench@sha256:1e9cf5c72a56794175b7d06ece036b92e296e6b7e9e9a7fa244026f6acea3859` (`linux/amd64`), launching Xvfb (`:99`) and Chromium CDP (`:9222`) on all `28` browser tasks and staging `/tmp/openclaw/uploads/<task_id>` (plus symlink `/tmp/openclaw/uploads/workspace`) for OpenClaw `2026.5.22` browser file uploads.
- **Strict real LLM-judge enforcement (`6` tasks)**: Requires a real judge API key (`GEMINI_API_KEY` for `gemini-3.1-pro-preview` by default) and fails loudly (non-zero verifier exit, no `reward.txt` fallback) if credentials are missing or `llm_checks_skipped > 0`. The synthetic mock judge is strictly opt-in via `CAB_ALLOW_MOCK_JUDGE=1`.
- **Full 107-task Oracle suite (with real Chromium CDP & real web-research screenshots)**:
  - All `24` local-mock browser Oracles drive live Chromium over CDP `:9222` (`cab_cdp_driver.mjs`) using `Page.navigate`, live DOM form submissions, `DOM.setFileInputFiles` uploads, and `Network.getCookies`.
  - All `4` live-web research Oracles navigate real Chromium tabs to live public URLs and capture `39` genuine `1280×900` viewport PNG screenshots via `Page.captureScreenshot` (zero synthetic solid-color placeholder images).
  - Verified mechanically by `tests/test_adapter_integrity.py` to contain zero occurrences of `MOCK_VERIFIER_TOKEN` or mock/verifier private paths across all 107 `solution/` directories.

## Generated Task Structure

Each generated task directory under `datasets/commerce-agent-bench/` follows the Harbor task format:

```text
datasets/commerce-agent-bench/
└── <task_id>/
    ├── task.toml                       # Task metadata, separate verifier, collect hooks, network allowlists, [[artifacts]]
    ├── instruction.md                  # Upstream workspace contract + task.md + integrity note
    ├── environment/
    │   ├── Dockerfile                  # Agent (`main`) image with /opt/mock_services stripped
    │   ├── .dockerignore               # Excludes mock/ from main's Docker build context
    │   ├── docker-compose.yaml         # Two-service (main + mock) or single-service compose spec
    │   ├── main_assets/                # Neutral cab-main-start.sh, cab-tcp-proxy.py, thin CLI wrappers
    │   ├── task_seed/                  # Public workspace/ inputs, task.md, and /task/README.md
    │   └── mock/                       # Present on the 85 mock-service tasks (isolated sidecar)
    │       ├── Dockerfile
    │       ├── cab-mock-start.py       # Drops to mocksvc, starts daemons, runs 5s early_terminate snapshot poller
    │       ├── cab-mock-collect.py     # [[verifier.collect]] hook exporting signed HTTP snapshot + mock_outputs
    │       ├── cab_mock_snapshot.py
    │       ├── cab_mock_spec.json
    │       ├── .verifier_token         # Rotated per generation via secrets.token_urlsafe(32)
    │       └── runtime/                # Task services/ launchers and non-answer mock_runtime seeds
    ├── solution/
    │   ├── solve.sh                    # Oracle entrypoint (uploaded only for `-a oracle`)
    │   ├── oracle_solve.py             # Public-interface Oracle solver
    │   ├── oracle_payload.json         # Pre-extracted Oracle action & deliverable specification
    │   └── cab_cdp_driver.mjs          # Present on all 28 browser tasks (Node v24 native-WebSocket CDP driver)
    └── tests/
        ├── Dockerfile                  # Separate verifier image ([verifier] environment_mode = "separate")
        ├── test.sh                     # Verifier entrypoint (execs grade_harbor.py; propagates non-zero errors)
        ├── grade_harbor.py             # Replays sidecar snapshot, overlays mock_outputs, enforces real LLM judge
        ├── verifier_meta.json          # Task verifier config and localhost mock URLs
        ├── .verifier_token             # Matching per-task token paired with environment/mock/.verifier_token
        ├── bench_core/                 # Upstream reward, llm_judge, and verifiers modules
        └── cases/<interface>/<platform>/<slug>/  # Pristine upstream grader/, rubric.json, private/, workspace/
```

Adapter package layout under `src/commerce-agent-bench/`:

```text
src/commerce-agent-bench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── openclaw_parity_prompt.j2           # Exact Scenario 1 prompt template matching upstream OpenClaw 2026.5.22 runner
├── pyproject.toml
├── uv.lock
├── run_commerce-agent-bench.yaml       # Harbor 0.29.0 job configuration (Oracle + OpenClaw 2026.5.22 parity block)
├── tests/
│   └── test_adapter_integrity.py       # Mechanical CI checks for zero solution leaks, counts, timeouts, and TOML policy
└── src/commerce_agent_bench/
    ├── __init__.py
    ├── main.py
    ├── adapter.py
    ├── cab_cdp.py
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
export GEMINI_API_KEY="<your-gemini-judge-api-key>"

# Run Oracle verification across the dataset (Harbor 0.29.0+)
uv run harbor run -y -d accio-org/commerce-agent-bench -a oracle

# Evaluate Harbor's built-in OpenClaw 2026.5.22 agent (see run_commerce-agent-bench.yaml
# for the full openclaw_config block with browser plugin, ccb profile, and imageModel)
uv run harbor run -y -d accio-org/commerce-agent-bench \
  -a openclaw \
  -m "openrouter/google/gemini-3-flash-preview" \
  --ak version=2026.5.22 \
  --ak skip_install=true \
  --ak thinking=medium \
  --ak prompt_template_path=src/commerce-agent-bench/openclaw_parity_prompt.j2
```

### Using Job Configurations

After generating tasks locally into `datasets/commerce-agent-bench`:

```bash
export GEMINI_API_KEY="<your-gemini-judge-api-key>"

# Run using the provided job configuration YAML (uncomment the openclaw block for agent runs)
uv run harbor run -c src/commerce-agent-bench/run_commerce-agent-bench.yaml
```

For the **6 tasks with LLM-judge rubric checks** (`browser-alibaba-yushengxm-shop-diagnosis`, `browser-web-research-electric-cargo-tricycle-market-report`, `browser-web-research-unitedenergytech-huayue-comparison`, `file-commerce-ops-gpon-olt-topology-diagram`, `file-commerce-ops-hengyan-english-site-build`, `file-commerce-ops-marketplace-listing-claim-substantiation`), `GEMINI_API_KEY` (default judge model: `gemini-3.1-pro-preview`, matching upstream `configs/openclaw.yaml`) **must** be exported in the host shell. Without a real judge key, those 6 trials fail loudly as verifier errors rather than silently falling back to a mock judge.

### Running Individual Trial

```bash
# Verify a deterministic task with Oracle (expect reward 1.0)
uv run harbor run -y -p datasets/commerce-agent-bench -i cli-stripe-ops-gauntlet -a oracle

# Verify an LLM-judge task with Oracle and real gemini-3.1-pro-preview (expect reward 1.0)
GEMINI_API_KEY="<your-gemini-judge-api-key>" \
  uv run harbor run -y -p datasets/commerce-agent-bench \
  -i file-commerce-ops-marketplace-listing-claim-substantiation -a oracle

# Verify a single task with NOP baseline (expect reward 0.0)
uv run harbor run -y -p datasets/commerce-agent-bench -i cli-stripe-ops-gauntlet -a nop
```

## Usage: Create Task Directories

```bash
cd src/commerce-agent-bench
uv sync
uv run commerce-agent-bench --output-dir ../../datasets/commerce-agent-bench --overwrite

# Run mechanical adapter integrity tests
uv run python -m unittest discover -v -s tests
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

Harbor `0.29.0+` natively includes the `openclaw` installed agent (`harbor/agents/installed/openclaw.py`), matching upstream Commerce Agent Bench's official OpenClaw (`2026.5.22`) harness under **Scenario 1** (`added_agents = ["None"]`, zero custom Python agent wrapper code).

- **Upstream config baseline vs proposed parity model**: Upstream `configs/openclaw.yaml` defaults to `model: openrouter/openai/gpt-5.5` with `openclaw_thinking: medium`, `openclaw_image: commercecraftbench/openclaw:ccb-v2026.5.22` (`OpenClaw 2026.5.22`, pre-installed in `acciolyk/accio_bench`), and `llm_judge_model: gemini-3.1-pro-preview`. For cost-efficient full-cohort parity (`107 tasks × 3 runs × 2 harnesses = 642 trials`), we propose passing the exact same explicit multimodal OpenRouter model identifier on both sides (e.g., `openrouter/google/gemini-3-flash-preview` via `--openclaw-model` on upstream and `-m` on Harbor, pending maintainer sign-off), keeping `thinking = "medium"` and `gemini-3.1-pro-preview` as the rubric judge on both sides.
- **Prompt, media-root, image-model, reasoning, and browser harness equivalence**:
  - `openclaw_parity_prompt.j2` wraps `instruction.md` with upstream `OPENCLAW_AGENT_DIRECTIVE` (before the workspace contract) and `openclaw_hint` (for `v2026.5.22`, before `## 操作规范（重要）`), matching `bench_core/harnesses/openclaw/runner.py:449-511` section-for-section except for the static `/tmp/openclaw/uploads/workspace/` symlink path wording (see `Notes & Caveats`).
  - **Image model (`openclaw models set-image`)**: `run_commerce-agent-bench.yaml` sets `openclaw_config.agents.defaults.imageModel.primary` to the same agreed multimodal model ID, matching the exact JSON written by `openclaw models set-image <model>`.
  - **Media local roots (`/task`)**: `environment/Dockerfile` patches `/usr/local/lib/node_modules/openclaw/dist/local-roots-*.js` (replacing the base image's stale `"/benchmark"` root with `"/task"`) so OpenClaw's media tools (`image`, `pdf`, `read`) can access `/task` and `/task/workspace` directly.
  - **OpenRouter `thinking` / `reasoning_effort` shim**: Verified offline against a loopback OpenRouter capture server inside `acciolyk/accio_bench` that `OpenClaw 2026.5.22 (a374c3a)` natively emits `"reasoning": {"effort": "medium"}` on `/v1/chat/completions` when `--thinking medium` is configured; upstream's `openrouter_shim.py` is caller-wins (`if has_top_level or has_nested_effort: return body_bytes`) and therefore passes these requests through unchanged. During the 8-task sanity run, we will still capture and compare one outgoing request body and one `/task/workspace` image read side-by-side across both harnesses.
  - **Browser profile & gateway**: `run_commerce-agent-bench.yaml` enables `plugins.entries.browser.enabled = true` and configures `browser.defaultProfile = "ccb"`, `browser.profiles.ccb = {driver: "openclaw", cdpUrl: "http://127.0.0.1:9222", attachOnly: true, color: "#FF4500"}`, `browser.ssrfPolicy.dangerouslyAllowPrivateNetwork = true`, and `agents.defaults.sandbox.browser.enabled = false`, while `cab-main-start.sh` stages `/tmp/openclaw/uploads/<task_id>` and `/tmp/openclaw/uploads/workspace` plus `/root/.openclaw/workspace -> /task`.
- **Parity protocol, failure accounting & denominator hygiene**:
  - Apply the identical 1-line `cli-xfer-customs-tiered-approval-routing` `file_id` verifier fix in the original-side parity fork (`original_parity_repo`) so both harnesses evaluate the exact same grading predicate.
  - **Grader failure accounting (`raw_reward.json` absent)**: `grade_harbor.py` raises a verifier error when a grader exits without writing `raw_reward.json` (whereas upstream scores that case `0`). During parity runs, inspect `/logs/verifier/verifier.log` and rerun **only** when the log shows a confirmed infrastructure cause (LLM judge failure / `llm_checks_skipped > 0`, sidecar `[[verifier.collect]]` error, or mock container startup failure). If a grader crashes on the agent's own output, score that trial `0` symmetrically on both sides without rerunning.
  - Execute the `4` live-web tasks on both harnesses within the same time window and audit their ATIF trajectories to verify zero `github.com` / `Accio-org` accesses.
  - Report both the full `107`-task Binary Pass Rate (%) and the `16`-task `early_terminate` subset separately.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| `openclaw@2026.5.22` | TBD (pending parity plan sign-off) | Binary Pass Rate (%) | TBD | 107 | TBD | TBD |

### Reproduction Commands

**Original benchmark (`Accio-org/CommerceAgentBench` @ `d38bd1711aa3926653452458a1be02c1efd12930`, with symmetric `file_id` patch on `cli-xfer-customs-tiered-approval-routing`):**

```bash
git clone https://github.com/Accio-org/CommerceAgentBench.git
cd CommerceAgentBench
git checkout d38bd1711aa3926653452458a1be02c1efd12930
uv sync
export OPENROUTER_API_KEY="<your-openrouter-key>"
export GEMINI_API_KEY="<your-gemini-judge-key>"
uv run commerce-agent-bench run --config configs/openclaw.yaml --openclaw-model "openrouter/<agreed-model>"
```

**Harbor adapter (`harbor >= 0.29.0`):**

```bash
cd src/commerce-agent-bench
uv sync
uv run commerce-agent-bench --output-dir ../../datasets/commerce-agent-bench --overwrite
cd ../..
export OPENROUTER_API_KEY="<your-openrouter-key>"
export GEMINI_API_KEY="<your-gemini-judge-key>"
# Set model_name and uncomment the openclaw agent block in run_commerce-agent-bench.yaml:
uv run harbor run -c src/commerce-agent-bench/run_commerce-agent-bench.yaml
```

## Notes & Caveats

- **OpenClaw prompt upload-path wording**: Upstream `runner.py` interpolates the per-task path `/tmp/openclaw/uploads/<task_id>/` inside `openclaw_hint`, whereas Harbor's static Jinja2 template `openclaw_parity_prompt.j2` references `/tmp/openclaw/uploads/workspace/`. `cab-main-start.sh` copies task inputs to `/tmp/openclaw/uploads/<task_id>` and symlinks `/tmp/openclaw/uploads/workspace -> /tmp/openclaw/uploads/<task_id>`, so browser `upload` actions resolve identically while keeping a single shared prompt template across all 107 tasks.
- **OpenClaw `2026.5.22` + Harbor `skip_install` compatibility**: `acciolyk/accio_bench` ships Node `v24.15.0` and `OpenClaw 2026.5.22 (a374c3a)` globally under `/usr/local/bin` rather than via `nvm`, and `OpenClaw 2026.5.22`'s `openclaw setup` runs baseline setup by default while rejecting Harbor `0.29.0`'s `--baseline` flag. `environment/Dockerfile` installs `/root/.nvm/nvm.sh` so Harbor's `. ~/.nvm/nvm.sh && nvm use 24` wrapper resolves the pre-installed `openclaw` binary cleanly (`openclaw --version` verified as `OpenClaw 2026.5.22 (a374c3a)`) and strips `--baseline` only from `openclaw setup`.
- **Container architecture (`linux/amd64`)**: All tasks pin `acciolyk/accio_bench@sha256:1e9cf5c72a56794175b7d06ece036b92e296e6b7e9e9a7fa244026f6acea3859` (`linux/amd64`). On Apple Silicon (`aarch64`) hosts, `environment/Dockerfile` patches Debian's `/usr/bin/chromium` `/proc/cpuinfo` `sse3` wrapper check and launches Chromium with `--no-zygote --disable-gpu --disable-software-rasterizer` so CDP `:9222` runs cleanly under QEMU/Rosetta emulation as well as native `x86_64` Linux.
- **Per-generation `.verifier_token` rotation**: Regenerating tasks via `uv run commerce-agent-bench --overwrite` mints a fresh `secrets.token_urlsafe(32)` token per mock task, written symmetrically to `environment/mock/.verifier_token` and `tests/.verifier_token`. All `task.toml`, `instruction.md`, `solution/`, and `tests/cases/` contents are deterministic across runs.
- **16 `early_terminate` form-submit tasks**: Upstream defines `[environment.early_terminate]` (`type = "http_json_poll"`, polling `/api/sessions` every `5s` for `status == "submitted"`) on 16 form-publishing tasks (`6` `browser-alibaba-*` publish tasks, `6` `cli-alibaba-*` publish tasks, `browser-shopify-product-candle`, `browser-shopify-product-yoga-mat`, `cli-alibaba-portable-projector-listing`, and `cli-alibaba-smartwatch-campaign`) to `SIGTERM` the agent shortly after first submission. Because Harbor controls the `main` container lifecycle from the host (and `mock` does not share `main`'s PID namespace), `cab-mock-start.py` runs the same 5-second `/api/sessions` poller inside `mock` and freezes the first submitted HTTP state snapshot (`frozen_early_terminate.json`) so post-submit exploratory requests cannot overwrite a valid first submission, while the agent inside `main` finishes its final assistant response normally. All 16 tasks carry `early_terminate_on_submit = true` in `[metadata]` and are reported both within the 107-task cohort and as a separate 16-task sub-slice in parity.
- **LLM-assisted graders (`6 / 107` tasks)**: `101` tasks are 100% deterministic (`[verifier] network_mode = "no-network"`). The `6` rubric-assisted tasks (`[verifier] network_mode = "public"`) require `GEMINI_API_KEY` (`gemini-3.1-pro-preview` by default, or `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` when `BENCH_LLM_JUDGE_PROVIDER` and `BENCH_LLM_JUDGE_MODEL` are overridden). Missing credentials or any skipped LLM check (`llm_checks_skipped > 0`) raises a verifier error instead of writing a false score; `CAB_ALLOW_MOCK_JUDGE=1` is strictly opt-in for offline plumbing tests.
- **Offline verifier & mock adjustments**: Verifier task directories are staged at `tests/cases/<interface>/<platform>/<slug>/` so shared verifiers (`bench_core.verifiers.freightos_v2`) see the exact upstream leaf directory name. Pure-Python `yaml` and `openpyxl` (+ `et_xmlfile`) are vendored into `tests/` for the two graders that import them so deterministic verification runs 100% offline. On `browser-freightos-*`, `mock/Dockerfile` symlinks pre-baked Express/cookie-parser dependencies from `/opt/mock_services/reddit_mock/node_modules`. On `browser-mail-calendar-supplier-meeting-workbench-ui`, the staged `start_services.sh` writes `mock_audit`/`mock_state` to `/var/lib/mocksvc/mock_outputs` inside `mock`. On `cli-xfer-customs-tiered-approval-routing`, `grader/verify_task.py` accepts `t.get("item_id") or t.get("file_id")` to match `box_cli`'s SQLite `tasks` schema.

## Installation / Prerequisites

- Docker (`24+`) with Docker Compose v2 and `linux/amd64` support (plus ~12 GB free disk space for the shared `acciolyk/accio_bench` base image).
- `uv` (`0.7+`) and Python `3.11+`.
- Harbor (`0.29.0+`, required for `[verifier] environment_mode = "separate"`, `[[verifier.collect]]` `service = "mock"`, and dynamic `[agent] network_mode = "allowlist"`).

```bash
# Pre-pull the shared upstream base image once
docker pull --platform linux/amd64 \
  acciolyk/accio_bench@sha256:1e9cf5c72a56794175b7d06ece036b92e296e6b7e9e9a7fa244026f6acea3859

# Install adapter package dependencies
cd src/commerce-agent-bench
uv sync
```

## Troubleshooting

- **First trial build takes several minutes**: `acciolyk/accio_bench` bundles OpenClaw `2026.5.22`, Chromium, Xvfb, Bun, Node.js, Python 3, and all 14 mock runtimes (~3.7 GB). Pre-pulling the digest once caches the base layers across all 107 tasks.
- **`Missing LLM judge credentials` error on the 6 rubric tasks**: Export `GEMINI_API_KEY` in the host shell running `harbor run` so `[verifier.env]` forwards it into the separate verifier container.
- **`CLI service unavailable` on CLI tasks**: Ensure Docker Compose v2 (`docker compose version`) is active so Harbor launches both `mock` and `main` and waits for `depends_on: service_healthy`.
- **Browser tasks slow under heavy concurrency**: Reduce `-n` / `n_concurrent_trials` to `2`–`4` on 6–8 CPU hosts, since each browser container runs Xvfb and Chromium.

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
