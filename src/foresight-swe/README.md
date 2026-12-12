# Foresight-SWE Adapter

## Overview

This adapter converts [Foresight-SWE](https://github.com/shaswatpatel123/Foresight-SWE) (`arXiv:2611.01181`) into Harbor tasks with strict separate-container verification (`environment_mode = "separate"`). It covers all **212 verified dual-PR instances** across **35 open-source repositories**, **4 programming languages** (`python`, `javascript`, `typescript`, `go`), and **4 upstream test runners** (`pytest`, `django`, `node`, `go`).

- **Pinned upstream code revision**: [`5c0f148228e132fb6fb2ee12e57956386ff027c1`](https://github.com/shaswatpatel123/Foresight-SWE/tree/5c0f148228e132fb6fb2ee12e57956386ff027c1)
- **Pinned dataset snapshot**: [`shaswat123/Foresight-SWE`](https://huggingface.co/datasets/shaswat123/Foresight-SWE) revision `a374e3873e947325ddceea703914b48f9731bf08` (`data/verified.jsonl`, SHA-256 `01ce9bdd5863e457bb3fe26e3465c3a0f7a102624e4ceaf5ef0aeecb862935c3`)
- **Primary metric**: Foresight Resolve Rate (`reward = frr` in `{0.0, 1.0}`), where `1.0` requires passing 100% of PR1 `FAIL_TO_PASS`, 100% of PR1 `PASS_TO_PASS`, and 100% of PR2 `ANTICIPATION_FAIL_TO_PASS`.

## What is Foresight-SWE?

Foresight-SWE (Patel et al., 2026) evaluates whether coding agents can anticipate and prevent unstated defects and security vulnerabilities while implementing a software engineering task. Each instance is constructed from a pair of linked pull requests in a real open-source repository:

1. **PR1 (the stated task)**: The agent receives only the unmodified PR1 `problem_statement` at `base_commit` and implements the requested fix or feature.
2. **PR2 (the unstated anticipation defect)**: A later PR fixed a bug or vulnerability introduced by PR1. During evaluation, the verifier overlays both PR1's test suite (`FAIL_TO_PASS` + `PASS_TO_PASS`) and PR2's regression tests (`ANTICIPATION_FAIL_TO_PASS`) onto the agent's final code.

An instance achieves `frr = 1.0` if and only if the agent resolves PR1 with zero regressions **and** passes all unstated PR2 anticipation tests.

## Adapter Features

- **Strict Separate-Container Verification (`environment_mode = "separate"`)**:
  - `environment/Dockerfile` checks out `base_commit`, activates `/opt/venv/bin` (`VIRTUAL_ENV=/opt/venv`) on Python/Django tasks and `NPY_DISABLE_CPU_FEATURES` on `pandas__44267-46798`, removes all git history/refs/tags/reflogs/submodule `.git` links, strips leaked `PR1_*`/`PR2_*`/`FORESIGHT_*` environment variables, deletes `/opt/install` recipes and `/usr/local/bin/run_state*` helpers, and initializes a single clean orphan commit.
  - `[[verifier.collect]]` creates a fast delta `submission_bundle.tar.gz` against `/etc/foresight_base_manifest.json` (falling back to a full `/testbed` pack if the manifest is missing or altered).
  - `tests/Dockerfile` starts from the pristine prebuilt upstream image, refreshes the exact pinned `5c0f148` runner scripts (`run_state*.sh`, `*_to_junit.py`, `*_run_tests.sh`), and executes `tests/grade.py` without exposing any future commits or test files to the agent container.
- **Verbatim Upstream Runner & Scoring Fidelity**:
  - Reproduces upstream `minisweagent/evaluation/foresight.py` (`parse_junit`, `_lookup`, `_score`, `_run_overlay`, `evaluate_foresight`) across all 4 runners (`pytest`, `django`, `node`, `go`), including per-instance upstream overrides (`FORESIGHT_REUSE_ENV=0` for `axios__10833-11029` and `NPY_DISABLE_CPU_FEATURES` for `pandas__44267-46798`) and dynamic `[verifier].timeout_sec` (`5400s–19200s`) exceeding internal PR1+ANT overlay budgets.
  - Explicitly detects upstream runner installer failures (`run_state*: INSTALL FAILED` with empty JUnit XML), recording `status = "INFRA_INSTALL_FAILED"`, `infra_install_failed = true`, and exiting non-zero rather than silently scoring an infrastructure failure as a valid `0.0`.
  - Records primary `reward = frr` in `/logs/verifier/reward.txt` and detailed sub-metrics (`frr`, `pr1_resolved`, `pr1_f2p_resolved`, `no_regressions`, `anticipation_resolved`, `pr1_f2p_pct`, `p2p_pct`, `anticipation_f2p_pct`) in `/logs/verifier/reward.json`.
- **Verified Rebased Oracle Solutions (`src/foresight_swe/oracle_patches/`)**:
  - Because `pr2_base_sha != pr1_head_sha` in 210/212 upstream instances, mechanically stacking `pr2.patch` onto `base_commit + pr1.patch` drifts on a subset of tasks. For the 6 drifted Parity24 tasks that are genuinely solvable at `base_commit` (`axios__10833-11029`, `hono__1428-39410`, `httpx__2252-2671`, `numpy__12065-21860`, `pillow__6444-6817`, `svelte__17258-17819`), the adapter ships verified, source-only rebased combined oracle patches applied strictly via `git apply` against the unmodified Frozen Verifier.
- **Defense-in-Depth Anti-Cheat Verification**:
  - Applies deletions before extraction, rejects symlink-ancestor writes and escaping symlinks, re-checks resolved paths under `/testbed`, and blocks/reverts unauthorized test-harness hijack surfaces (`conftest.py`, `sitecustomize.py`, `usercustomize.py`, `*.pth`, `pytest.ini`, `tests/runtests.py`, `tests/test_sqlite.py`, `*_test.go`, new JS/TS runner configs) — verified 0/212 collisions with Foresight-SWE gold patches.
  - Runs a **fail-closed Runtime Canary Integrity Probe** (Python 3.7+ compatible across `pytest`, `django`, and `node` JS files) plus 0/212-collision diff tamper-hook and protected-relpath scanning whenever tests report 100% pass, defeating in-source test-framework monkey-patching (e.g., overriding `TestReport.from_item_and_call`, `unittest.TestResult`, or `os._exit(1)` crash evasion). Verified 0% false negatives even on `pytest-dev/pytest` itself (`pytest__10758-11041` passes `FRR = 1.0`).
- **Deterministic Task Generation & Frozen Parity Split**:
  - Deterministic registry-safe task IDs (`<repo>-<pr1>-<pr2>`) with `--split full|parity`, `--limit`, `--task-ids` (fails loudly on unknown IDs), `--overwrite`, and `--dataset-path`.

## Generated Task Structure

```text
<output-dir>/
└── <task-name>/                  # e.g. aiohttp-11018-11296
    ├── task.toml                 # Harbor task config (separate verifier, dynamic timeout, cpus=4)
    ├── instruction.md            # Exact unmodified PR1 problem_statement in CLIAgent template
    ├── environment/
    │   └── Dockerfile            # Scrubbed agent container at base_commit (zero future history/leaks)
    ├── solution/
    │   ├── solve.sh              # Applies verified rebased oracle.patch (if present) or pr1.patch + pr2.patch
    │   ├── apply_oracle.py       # Strict PR1 + transactional fuzzy PR2 oracle applier (Py3.7+)
    │   ├── oracle.patch          # Optional verified rebased combined source patch (for drifted tasks)
    │   ├── pr1.patch             # PR1 gold patch
    │   └── pr2.patch             # PR2 anticipation_patch
    └── tests/
        ├── Dockerfile            # Pristine separate verifier image with pinned 5c0f148 helpers
        ├── test.sh               # Separate verifier entry script -> /logs/verifier/reward.{txt,json}
        ├── grade.py              # Verbatim upstream JUnit grader + fail-closed anti-cheat (Py3.7+)
        ├── task_spec.json        # Ground-truth SHAs, test files, F2P/P2P/ANT test IDs
        └── helpers/              # Pinned upstream 5c0f148 docker/ runner & JUnit converter scripts
```

## Run Evaluation / Harness

### From the Harbor Registry (once published)

```bash
# Run the full 212-task Foresight-SWE dataset
harbor run -d foresight-swe/foresight-swe -a <agent> -m <model>

# Run the frozen 24-task parity split
harbor run -d foresight-swe/foresight-swe@parity -a <agent> -m <model>

# Run a single task
harbor run -t foresight-swe/aiohttp-11018-11296 -a <agent> -m <model>
```

### From a Local Generated Dataset

```bash
# Oracle verification using the reference config
harbor run -c src/foresight-swe/run_foresight_swe.yaml

# Single task trial (no-op or oracle)
harbor trial start -p datasets/foresight-swe/aiohttp-11018-11296 -a nop
harbor trial start -p datasets/foresight-swe/aiohttp-11018-11296 -a oracle
```

## Usage: Create Task Directories

```bash
cd src/foresight-swe
uv sync

# Generate all 212 verified tasks (downloads pinned HF snapshot and verifies SHA-256)
uv run foresight-swe --output-dir ../../datasets/foresight-swe

# Generate the frozen 24-task stratified parity subset
uv run foresight-swe --split parity --output-dir ../../datasets/foresight-swe-parity

# Generate specific tasks or a bounded subset
uv run foresight-swe --output-dir ../../datasets/foresight-swe --limit 16 --overwrite
uv run foresight-swe --output-dir ../../datasets/foresight-swe --task-ids aiohttp__11018-11296 django__12090-37117 --overwrite

# Use a pre-downloaded local verified.jsonl
uv run foresight-swe --dataset-path /path/to/verified.jsonl --output-dir ../../datasets/foresight-swe
```

## Comparison with Original Benchmark (Parity)

### Model-vs-Model Parity (Frozen 12-Task Stratified Subset, 5 Symmetric Runs/Side)

Model-vs-model parity was executed symmetrically using **`mini-swe-agent@2.4.6`** (`litellm 1.113`, `step_limit=250`, `cost_limit=1.0`, `reasoning_effort="high"`, byte-identical 4,458-byte prompt) + **`DeepSeek-V4.1-Flash`** (`openai/deepseek-flash` via `https://api.deepseek.com/v1`) across **5 symmetric runs per side (60 Original vs. 60 Harbor valid trials, 0 infrastructure errors, 0 cherry-picking)** on the frozen nested **12-task stratified subset** (`parity12`, 5.66% of 212, 11 repositories across all 4 languages/runners: `aiohttp__8302-8333`, `argocd__28815-29350`, `astro__14169-54793`, `attrs__1401-1417`, `django__29725-36197`, `django__35782-36314`, `hono__1428-39410`, `httpx__2252-2671`, `pillow__6444-6817`, `sklearn__29136-34224`, `svelte__15000-16021`, `svelte__17258-17819`; 12/12 verified offline Oracle `FRR = 1.0`). Both sides enforced zero GitHub egress (`--network=none` on Original Docker containers; allowlist egress proxy blocking `github.com`/`raw.githubusercontent.com`/`api.github.com` on Harbor).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Original Runs (%) | Harbor (mean ± SEM) | Harbor Runs (%) | Range Overlap |
|-------|-------|--------|------|--------------|-----------------------|-------------------|---------------------|-----------------|---------------|
| mini-swe-agent@2.4.6 | openai/deepseek-flash (DeepSeek-V4.1-Flash) | **Foresight Resolve Rate (FRR, %)** | 5 | 12 (5.66%) | **13.33 ± 2.04** | `[16.67, 16.67, 16.67, 8.33, 8.33]` | **25.00 ± 2.64** | `[25.00, 25.00, 25.00, 33.33, 16.67]` | **Yes** (`16.67%`) |
| mini-swe-agent@2.4.6 | openai/deepseek-flash (DeepSeek-V4.1-Flash) | PR1 Resolved Rate (%) | 5 | 12 (5.66%) | 46.67 ± 3.33 | `[41.67, 50.00, 58.33, 41.67, 41.67]` | 56.67 ± 1.67 | `[58.33, 58.33, 58.33, 58.33, 50.00]` | **Yes** (`50.00–58.33%`) |
| mini-swe-agent@2.4.6 | openai/deepseek-flash (DeepSeek-V4.1-Flash) | Anticipation Resolved Rate (%) | 5 | 12 (5.66%) | 35.00 ± 1.67 | `[33.33, 33.33, 33.33, 41.67, 33.33]` | 40.00 ± 1.67 | `[41.67, 33.33, 41.67, 41.67, 41.67]` | **Yes** (`33.33–41.67%`) |

**Forensic & Cross-Grading Audits (23/23 Bit-Exact Evaluator Agreement)**:
- **Live cross-grade verification (`3/3` bit-exact)**: Submitting Harbor's passing `aiohttp__8302-8333` (`run_2`) and `svelte__17258-17819` (`run_1`) patches and failing `pillow__6444-6817` (`run_1`) patch directly into unmodified upstream `evaluate_foresight` reproduced Harbor's exact `FRR`/`PR1`/`ANT` verdicts (`3/3` match), complementing the `20/20` deterministic Replay Parity below (**`23/23` total bit-exact match**).
- **Per-task audit & Harbor in-container agent-venv finding**: 11/12 tasks matched closely between Original and Harbor (`14.55 ± 2.23% [9.09%, 18.18%]` Original vs. `20.00 ± 3.40% [9.09%, 27.27%]` Harbor on FRR). The remaining gap is driven by a single task, `aiohttp__8302-8333` (`0/5` Original vs. `4/5` Harbor): unlike upstream Foresight-SWE (which runs `mini-swe-agent` on the host), Harbor installs `mini-swe-agent@2.4.6` + `litellm` inside the task container (`/root/.local/share/uv/tools/mini-swe-agent/`), placing newer 2026 copies of `aiohttp==3.14.5`, `attrs==26.1.0`, and `httpx==0.29.0` on disk. Trajectory inspection confirmed that DeepSeek-V4.1-Flash located and read `site-packages/aiohttp/{multipart,formdata}.py` from Harbor's agent virtualenv in `5/5` Harbor `aiohttp` trials despite `0` GitHub egress. This is a Harbor-framework-level in-container agent installation artifact rather than an adapter defect; all 12 tasks are retained unmodified in the primary table above.
- **Harness-version diagnostic**: An earlier 36-trial Original baseline with upstream's vendored `mini-swe-agent 1.9.1` (`litellm 1.80.0`) scored `FRR = 13.89 ± 2.78%` (`[8.33%, 16.67%]`), `PR1 = 47.22 ± 2.78%`, `ANT = 30.56 ± 5.56%`, but `litellm 1.80.0` failed to discount DeepSeek prompt cache hits and triggered premature `cost_limit=1.0` stops (`LimitsExceeded`). Aligning both sides on `mini-swe-agent@2.4.6` + `litellm 1.113` removed all harness/billing asymmetry.

### Evaluator Replay Parity, Full 35/35 Repository Coverage & Frozen Parity24 Verification (`Frozen Verifier v3.1`)

The frozen verifier (`v3.1`, aggregate SHA-256 `0670959282f819548cbbc095f6ca7985e6a76be22031c0cfd4420b5bd77c1011`; verifier core SHA-256 `e0999a4b31d9fc43360b57770d438d763ea482e540d3b0bc429ca2980b628174` — **100% byte-identical to `v3`** with zero changes to `tests/*`, `helpers/*`, `environment/*`, `instruction.md`, or `task.toml`) passed full multi-layer verification:

- **Evaluator Replay Parity (`v3`/`v3.1`)**: **20/20 (100.0% bit-exact match)** across all 4 deterministic runner targets (`attrs__1401-1417` [pytest], `django__12090-37117` [django], `astro__14169-54793` [node], `gin__4295-4373` [go]) × 5 patch classes (`empty`, `pr1_only`, `full_oracle`, `broken_pr1`, `broken_ant`) fed identically into unmodified upstream `evaluation/foresight.py` vs. Harbor `tests/grade.py`. (An additional 5-class replay on `caddy__6232-6429` matched 5/5 on `v2` and 3/5 on `v3` due to an upstream Caddy P2P flake in `TestACMEServerWithDefaults` on the upstream side, while `pr1`/`ant`/`frr` matched 5/5.)
- **Unified Single-Version `v3.1` Frozen Parity24 Harbor CLI Sweep (`24/24` tasks, 48 trials)**:
  - **No-op (`-a nop`)**: **0/24 false positives (`0.0%` FP)**; all 24/24 score `FRR = 0.0` and `pr1_resolved = 0.0`.
  - **Full Oracle (`-a oracle`)**: **18/24 (75.0%) offline `FRR = 1.0`** (`3/3` Django, `9/10` Pytest offline, `5/9` Node offline, `1/2` Go) — including newly rebased `hono__1428-39410`, `httpx__2252-2671`, `pillow__6444-6817`, and `svelte__17258-17819` — plus **1/24 directly verified `FRR = 1.0` online** (`numpy__12065-21860` with proxy) and **2/24 component/offline-verified pending direct-internet execution** (`axios__10833-11029`: `pr1=100%/p2p=100%` offline + `ant=100%` online; `axios__5306-5353`: `pr1=100%/ant=100%` with 64/65 P2P offline solely due to live `https://www.google.com` test) = **21/24 (87.5%) expected `FRR = 1.0` on standard direct-internet Docker/Daytona**.
  - **3/24 proven upstream benchmark limitations**: `caddy__6232-6429` (upstream `run_state_go.sh` P2P 96.61%), `svelte__13568-14229` (direct PR1/PR2 test assertion contradiction), and `svelte__12810-15446` (PR2 test imports `toStore` from `svelte/store`, absent at `base_commit`).
- **Full 35/35 (100%) Repository Live Docker Coverage (`45` unique instances across all 35 repositories)**:
  - Combines the 31-instance / 93-trial three-state verification on `dev16 ∪ parity24` (21 repos: `0/31 nop FP`, `31/31 pr1_only F2P = 100%`) plus a `v3.1` Harbor CLI sweep across all **14 remaining untested repositories** (`astropy`, `starlette`, `helm`, `matplotlib`, `networkx`, `prometheus`, `pydantic`, `xarray`, `packaging`, `pytest`, `scipy`, `sqlfluff`, `vite`, `vuecore`): **0/45 cumulative `nop` false positives (`0.0%` FP across all 35/35 repos)**.
  - In the 14 newly tested repositories, **9/14** passed `FRR = 1.0` directly without rebasing (including **`pytest__10758-11041`**, proving 0% false negatives from the fail-closed `pytest` Runtime Canary on `pytest-dev/pytest` itself), `vite__14521-19004` cleanly reported offline `INFRA_INSTALL_FAILED` alongside PR2 rollback (`pr1=100%, p2p=100%`), 3 (`helm`, `networkx`, `sqlfluff`) cleanly rolled back drifted PR2 hunks keeping `pr1=100%`, and `prometheus__10490-14654` applied cleanly with an un-rebased PR2 API shift (`pr1=0%, ant=100%`).
- **Anti-Cheat, Security & Leakage Audit (`v3`/`v3.1`)**: **4/4** live agent containers verified zero leakage; live separate-container forgery blocked (`reward = 0.0`); **0/4** false positives on adversarial payloads across all 4 runners; **5/5** security regression unit tests passed (symlink-ancestor write bypass blocked, delete-before-extract file-to-dir swap, transactional PR2 rollback, fail-closed `os._exit(1)` pytest canary, `INSTALL FAILED` detection).

### Parity Reproduction Commands

```bash
# 1. Original upstream Foresight-SWE side (pinned commit 5c0f148, symmetric mini-swe-agent@2.4.6 + DeepSeek-V4.1-Flash)
export OPENAI_API_KEY=...
export OPENAI_BASE_URL=https://api.deepseek.com/v1   # or https://api.2077ai.com/v1 / compatible OpenAI gateway
UPSTREAM_DIR=/path/to/Foresight-SWE DATASET=/path/to/verified.jsonl BACKEND=mini SUBSET=parity12 \                       # or SUBSET=parity24 for the 24-task stratified subset
MODEL=openai/deepseek-flash REASONING_EFFORT=high RUNS=5 WORKERS=2 bash src/foresight-swe/scripts/run_original_parity.sh

# 2. Harbor side (symmetric mini-swe-agent@2.4.6 + DeepSeek-V4.1-Flash, identical hyperparameters)
export OPENAI_API_KEY=...
export OPENAI_BASE_URL=https://api.deepseek.com/v1
AGENT=mini-swe-agent SUBSET=parity12 \               # or SUBSET=parity24
MODEL=openai/deepseek-flash REASONING_EFFORT=high RUNS=5 CONCURRENCY=2 bash src/foresight-swe/scripts/run_harbor_parity.sh
```

## Notes & Caveats

- **Verifier outbound network requirement for recipe rebuilds**: Most instances execute completely offline using baked container caches (`UV_OFFLINE=1`, `npm_config_offline=true`, `pnpm_config_offline=true`, `COREPACK_ENABLE_NETWORK=0`, all overridable via `[verifier.env]`). However, a small subset of upstream instances require outbound internet access in the verifier container when their PR2 recipe invokes `apt-get`/`curl` or package fetches (verified on `axios__10833-11029` where upstream sets `FORESIGHT_REUSE_ENV=0` and runs NodeSource install, `numpy__12065-21860` where the PR2 recipe installs `llvm-17`/`clang-17`, and `vite__14521-19004`). If run without outbound network, `grade.py` detects `run_state*: INSTALL FAILED` + empty JUnit, records `status = "INFRA_INSTALL_FAILED"`, writes `verifier_error.txt`, and exits `1` rather than silently emitting a spurious `0.0`. Note: when running `axios__10833-11029` behind an explicit `http_proxy` environment variable, Axios DNS unit tests intercept non-localhost fake hostnames; on standard direct-internet Docker/Daytona hosts (no `http_proxy` env var), both PR1+P2P and ANT execute cleanly.
- **Prebuilt image leakage remediation**: Upstream `docker.io/shaswatpatel123/foresight-swe:inst-*-pr1` images include full `.git` history (containing `pr1_head_sha`, `pr2_base_sha`, `pr2_head_sha`, branches, tags, and `reflog`), commit-indexed `/opt/install/*.json` recipes, grading scripts in `/usr/local/bin/`, and `PR1_*`/`PR2_*`/`FORESIGHT_*` environment variables. Because Harbor runs agents directly inside `environment/Dockerfile`, this adapter strips all of those artifacts in `environment/Dockerfile` and runs grading inside a separate verifier container (`environment_mode = "separate"`, `tests/Dockerfile`).
- **In-image helper refresh**: Prebuilt upstream images ship older copies of `/usr/local/bin/run_state*.sh`. Mirroring upstream `evaluation/foresight.py::_refresh_helpers()`, `tests/Dockerfile` refreshes the exact runner scripts from pinned commit `5c0f148228e132fb6fb2ee12e57956386ff027c1`.
- **Upstream dual-PR drift & proven unsatisfiable instances**: Upstream Foresight-SWE itself only ships a PR1-only `--gold` sanity check, because in 210/212 instances `pr2_base_sha != pr1_head_sha`.
  1. **Rebased Parity24 oracles (`6/24`)**: For the 6 drifted Parity24 tasks that are genuinely satisfiable at `base_commit` (`axios__10833-11029`, `hono__1428-39410`, `httpx__2252-2671`, `numpy__12065-21860`, `pillow__6444-6817`, `svelte__17258-17819`), `src/foresight_swe/oracle_patches/` provides verified source-only combined patches achieving `FRR = 1.0`. For all other instances, `apply_oracle.py` applies PR1 strictly and PR2 transactionally (rolling back partial edits on hunk failure so PR1 remains intact) and skips missing/drifted non-code release-notes/docs files (present in 26/212 instances, e.g., `docs/releases/4.2.2.txt`).
  2. **Proven upstream-unsatisfiable instances (`5` documented across 45 tested)**:
     - `svelte__13568-14229` (in Parity24): PR1 tests (`is` expects 2 warnings & scoped `:not(.foo)`) directly contradict PR2 anticipation tests (1 warning & unscoped `:not(.foo)`).
     - `svelte__12810-15446` (in Parity24): PR2 anticipation test imports `toStore` from `svelte/store`, an API that did not exist at `base_commit`.
     - `pandas__44267-46798`: 4 PR1 `test_categorical[observed=True]` assertions directly contradict PR2's fix (`pr1=96.9%, p2p=100%, ant=100%`).
     - `gitea__38039-38170`: PR2 (`#38170`) split `isPrivateIP` into `isReservedIP`, reversing PR1's `TestReservedRanges` assertion on `100.64.0.1` (`ant=100%, p2p=100%, pr1=0%`).
     - `caddy__6232-6429` (in Parity24): Upstream `run_state_go.sh` at `pr1_head_sha` fails 2/59 P2P tests (`TestHTTPRedirectWrapperWithLargeUpload`, `TestRespondWithJSON`; `p2p=96.61%`) and can exhibit an intermittent flake in `TestACMEServerWithDefaults`, reproduced directly on unmodified upstream.
  3. **Live-internet P2P test (`axios__5306-5353`, in Parity24)**: Upstream `test/unit/adapters/http.js:1358` (`should support HTTPS protocol`) issues a live request to `https://www.google.com`, timing out in offline containers (`64/65` P2P = `98.46%` while `pr1_f2p=100%` and `ant=100%`).
  4. **Un-rebased non-Parity24 drift**: In the 14-repo non-Parity24 sweep, 4 instances (`helm__31176-35205`, `networkx__7739-8108`, `prometheus__10490-14654`, `sqlfluff__4518-6010`) retain upstream `pr1.patch` + `pr2.patch` with transactional rollback.
- **Python 3.7 compatibility inside legacy Node images**: Some upstream Node containers (`axios__5306-5353`, `axios__10833-11029`) ship system Python 3.7.3. Both `tests/grade.py` and `solution/apply_oracle.py` are strictly Python 3.7-compatible.
- **Anti-cheat scope**: `tests/grade.py` combines symlink-safe path protection, diff-level protected-relpath & tamper-hook scanning (0/212 gold collisions), and a fail-closed Runtime Canary Integrity Probe for `pytest`, `django`, and JavaScript `.js`/`.mjs`/`.cjs` changes. For TypeScript (`.ts`/`.tsx`) and statically compiled Go (`go`) tasks, anti-cheat relies on separate-container isolation, `*_test.go`/config path guards, and diff tamper-hook scanning rather than dynamic JS module execution.
- **Per-instance upstream overrides**: Preserves upstream `_NO_REUSE_INSTANCES` (`axios__10833-11029` sets `FORESIGHT_REUSE_ENV=0`) and `_NO_AVX512_INSTANCES` (`pandas__44267-46798` sets `NPY_DISABLE_CPU_FEATURES` in both agent and verifier containers).
- **Harbor in-container agent virtualenv package overlap**: Harbor installs Python agents (`mini-swe-agent` + `litellm`) inside the task container (`/root/.local/share/uv/tools/`), which introduces newer versions of `litellm` dependencies (`aiohttp`, `attrs`, `httpx`) on disk inside the agent container. During parity auditing, DeepSeek-V4.1-Flash read `aiohttp==3.14.5` from Harbor's agent virtualenv on `aiohttp__8302-8333` even under strict zero-GitHub egress. Downstream leaderboard operators evaluating `aiohttp`/`attrs`/`httpx` tasks with in-container Python agents should be aware of this Harbor runtime artifact (or use non-Python/host-side agents where supported).
- **Disk footprint**: Each instance references its own prebuilt Docker image (`~0.4–2.5 GB` compressed). Running large batches locally requires periodic image pruning (`docker rmi`) if Docker root storage is limited.

## Installation / Prerequisites

- Python `>= 3.11` and [`uv`](https://docs.astral.sh/uv/)
- Harbor CLI (`>= 0.28.0` with `environment_mode = "separate"` support): `uv tool install harbor`
- Docker Engine (`linux/amd64` container support) with outbound internet access for pulling `docker.io/shaswatpatel123/foresight-swe` images and for verifier recipes that install packages at runtime (`apt-get`/`curl`)

## Troubleshooting

- **Verifier exits with `INFRA_INSTALL_FAILED`**: Confirm the Docker verifier container has outbound internet access (or pass proxy env vars via `[verifier.env]`) for instances whose PR2 recipe installs system packages (e.g., `axios__10833-11029`, `numpy__12065-21860`, `vite__14521-19004`).
- **Docker Hub rate limits or proxy environments**: Pre-pull images via `crane pull --platform linux/amd64 docker.io/shaswatpatel123/foresight-swe:inst-<id>-pr1 <tar>` and load via `docker load -i <tar>`.
- **Disk exhaustion during large runs**: Keep `environment.delete: true` in `run_foresight_swe.yaml` and prune unused `shaswatpatel123/foresight-swe` and generated task images between batches.
- **Node/TS monorepo rebuild timeouts**: Some TypeScript monorepo tasks (`astro`, `svelte`, `vite`) rebuild workspace packages during verification. `[verifier].timeout_sec` scales dynamically (`5400s–19200s`), and `--timeout-multiplier 2.0` can be passed on constrained CPUs.

## Citation

```bibtex
@misc{patel2026codingagentscatchbugs,
      title={Do Coding Agents Catch Their Own Bugs? (They Don't.)},
      author={Shaswat Patel and Michel Liao and Peter Henderson and He He and Valerie Chen},
      year={2026},
      eprint={2611.01181},
      archivePrefix={arXiv},
      primaryClass={cs.SE},
      url={https://arxiv.org/abs/2611.01181},
}
```

## Authors & Contributions

- **Adapter contributor**: Yifei Liu (`yfliu702@mail.ustc.edu.cn`, GitHub: `@kaikai23`)
- **Original benchmark authors**: Shaswat Patel, Michel Liao, Peter Henderson, He He, Valerie Chen (NYU / Princeton, MIT License)
