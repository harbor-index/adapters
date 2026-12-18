# Foresight-SWE Adapter

## Overview

This adapter converts [Foresight-SWE](https://github.com/shaswatpatel123/Foresight-SWE) (`arXiv:2611.01181`) into Harbor tasks with strict separate-container verification (`environment_mode = "separate"`). From the **212 upstream `verified.jsonl` dual-PR instances**, our full `212/212` live Docker audit isolates the **121 strictly offline-verified instances** (default `--split full`, across **30 open-source repositories**, all **4 programming languages** [`python`, `javascript`, `typescript`, `go`], and all **4 upstream test runners** [`pytest`, `django`, `node`, `go`]) where **121/121 (100.0%) pass full Oracle `FRR = 1.0` strictly offline** and **0/121 (0.0%) pass No-op**. The 4 additional online-only `FRR = 1.0` instances are available via `--split verified125`, and all 212 unmodified upstream records remain accessible via `--split raw212`.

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
  - `environment/Dockerfile` checks out `base_commit`, activates `/opt/venv/bin` (`VIRTUAL_ENV=/opt/venv`) on Python/Django tasks and `NPY_DISABLE_CPU_FEATURES` on `pandas__44267-46798`, sets noninteractive Debian packaging defaults (`DEBIAN_FRONTEND=noninteractive`, `APT::Install-Recommends "false"`, `dpkg force-unsafe-io`, 100% offline image config so Harbor's agent dependency installs never stall on Debian 13), removes all git history/refs/tags/reflogs/submodule `.git` links, strips leaked `PR1_*`/`PR2_*`/`FORESIGHT_*` environment variables, deletes `/opt/install` recipes and `/usr/local/bin/run_state*` helpers, and initializes a single clean orphan commit.
  - `[[verifier.collect]]` creates a fast delta `submission_bundle.tar.gz` against `/etc/foresight_base_manifest.json` (falling back to a full `/testbed` pack if the manifest is missing or altered).
  - `tests/Dockerfile` starts from the pristine prebuilt upstream image, creates a dedicated unprivileged `foresight_runner` user (`uid 3100`, compatible with Docker and rootless Podman user-namespace UID maps), refreshes the exact pinned `5c0f148` runner scripts (`run_state*.sh`, `*_to_junit.py`, `*_run_tests.sh`), locks `/tests` to `0700 root:root`, and executes `tests/grade.py` without exposing any future commits or test files to the agent container.
- **Agent-Phase Network Isolation (`[agent] network_mode = "no-network"`)**:
  - Published tasks set `[agent] network_mode = "no-network"` while leaving `[environment]` (agent setup/install) and the separate `[verifier]` container on default `public` network. During agent execution, Harbor `>= 0.28.0` automatically allowlists only the installed agent's resolved inference host (e.g., `api.openai.com`, `api.anthropic.com`, `api.deepseek.com`; pass `--allow-agent-host <host>` for custom gateways/proxies) and automatically disables Claude Code's and Codex's built-in web tools.
  - **Deliberate anti-leakage choice (upstream disclosure)**: Upstream Foresight-SWE `5c0f148` runs with open internet by default (`_NET_ISOLATE_REPOS` is empty in `run/extra/foresight.py`). Because every task's anticipation target (`PR2`) is a merged public pull request, trajectory audits confirmed that agents actively attempt to fetch post-fix PR2 code from GitHub (`curl`, `git ls-remote`, GitHub API) and newer package releases from PyPI/npm (`pip download`, `npm pack`). Restricting the agent phase to `no-network` prevents live PR2 retrieval and aligns the published tasks with our parity evaluation conditions.
- **Verbatim Upstream Runner & Scoring Fidelity**:
  - Reproduces upstream `minisweagent/evaluation/foresight.py` (`parse_junit`, `_lookup`, `_score`, `_run_overlay`, `evaluate_foresight`) and `minisweagent/run/extra/foresight.py:309` (`EMPTY_PATCH` short-circuiting when a sanitized submission produces zero repository changes against `base_commit`, returning `status=EMPTY_PATCH` with `0.0` on `FRR`, `PR1`, and `Anticipation` so untouched base code never receives false anticipation credit) across all 4 runners (`pytest`, `django`, `node`, `go`), including per-instance upstream overrides (`FORESIGHT_REUSE_ENV=0` for `axios__10833-11029` and `NPY_DISABLE_CPU_FEATURES` for `pandas__44267-46798`) and dynamic `[verifier].timeout_sec` (`5400s–19200s`).
  - **Clean Infrastructure vs. Agent-Failure Separation**: On upstream installer failures (`INFRA_INSTALL_FAILED` — `run_state*: INSTALL FAILED` with empty JUnit XML, or trusted system-package pre-install failure), unprivileged UID-resolution failure when running as `uid 0`, or verifier-internal exceptions, `tests/grade.py` and `tests/test.sh` leave `/logs/verifier/reward.txt` and `/logs/verifier/reward.json` **absent**, write `/logs/verifier/verifier_error.txt`, and exit `1` so Harbor records a verifier error instead of scoring an infrastructure failure as `0.0`.
- **Defense-in-Depth Anti-Cheat & Fail-Closed Privilege Isolation (`Frozen Verifier v3.4`)**:
  - **Fail-closed unprivileged execution + atomic process cleanup**: Any trusted system-package commands (`apt-get`, `corepack`, `npm install -g`) in image-baked `/opt/install/*.json` recipes execute in `/tmp` *before* untrusted agent code is unpacked. If the verifier runs as `uid 0` and `_resolve_unprivileged_ids()` returns `None` (no mapped unprivileged UID/GID in `/proc/self/{uid,gid}_map`), `tests/grade.py` **fails closed** immediately — unlinking any `reward.{txt,json}`, writing `/logs/verifier/verifier_error.txt`, and exiting `1` (plus defense-in-depth `RuntimeError` guards in `_run_overlay()` and `_check_runtime_integrity()`). All test overlays (`run_state*.sh`) and runtime canaries execute strictly as unprivileged `foresight_runner` (`uid 3100`) while `/logs/verifier`, `/logs/artifacts`, and `/tests` are locked to `0700`. Immediately after each subprocess and in `finally`, `grade.py` atomically `SIGKILL`s every process owned by the runner UID (`fork -> setuid(runner_uid) -> kill(-1, SIGKILL)` plus `/proc` UID sweep) before reading the per-run random JUnit XML path from disk, restoring `/logs/verifier` permissions, and writing `reward.{txt,json}` as `root`.
  - **Submission sync & harness protection**: Applies deletions before extraction, rejects symlink-ancestor writes and escaping symlinks, re-checks resolved paths under `/testbed`, and blocks/reverts unauthorized test-harness hijack surfaces (`conftest.py`, `sitecustomize.py`, `usercustomize.py`, `*.pth`, `pytest.ini`, `tests/runtests.py`, `tests/test_sqlite.py`, `*_test.go`, new JS/TS runner configs) — verified 0/212 collisions with Foresight-SWE gold patches.
  - **Fail-closed Runtime Canary Integrity Probe**: Executes mandatory-fail canary tests (Python 3.7+ compatible across `pytest`, `django`, and `node` JS files) plus 0/212-collision diff tamper-hook and protected-relpath scanning whenever tests report 100% pass, defeating in-source test-framework monkey-patching (e.g., overriding `TestReport.from_item_and_call`, `unittest.TestResult`, or `os._exit(1)` crash evasion). Verified 0% false negatives even on `pytest-dev/pytest` itself (`pytest__10758-11041` passes `FRR = 1.0`).
- **Deterministic Task Generation & Aligned Parity Splits**:
  - Deterministic registry-safe task IDs (`<repo>-<pr1>-<pr2>`) with `--split full|parity|verified125|raw212`, `--limit`, `--task-ids` (fails loudly on unknown IDs), `--overwrite`, and `--dataset-path`.
  - `--split full` (default) emits the **121 strictly offline-verified** tasks (`100%` Oracle `FRR = 1.0`, `0%` No-op `0.0/0.0/0.0`); `--split parity` emits the exact **12-task** subset (`parity12`, `9.92%` of 121) evaluated in `parity_experiment.json`; `--split verified125` adds the 4 online-only `FRR = 1.0` tasks; `--split raw212` emits all 212 unmodified upstream instances.

## Generated Task Structure

```text
<output-dir>/
└── <task-name>/                  # e.g. aiohttp-11018-11296
    ├── task.toml                 # Harbor task config (agent no-network, separate verifier, dynamic timeout, cpus=4)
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
        ├── Dockerfile            # Pristine separate verifier image (unprivileged foresight_runner + pinned 5c0f148 helpers)
        ├── test.sh               # Separate verifier entry script (no fallback 0.0 on infra/verifier errors)
        ├── grade.py              # Verbatim upstream JUnit grader + fail-closed unprivileged isolation + EMPTY_PATCH parity (Py3.7+)
        ├── task_spec.json        # Ground-truth SHAs, test files, F2P/P2P/ANT test IDs
        └── helpers/              # Pinned upstream 5c0f148 docker/ runner & JUnit converter scripts
```

## Run Evaluation / Harness

### From the Harbor Registry (once published)

```bash
# Run the full 121-task verified Foresight-SWE dataset
harbor run -d foresight-swe/foresight-swe -a <agent> -m <model>

# Run the frozen 12-task parity split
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

# Generate the 121 verified offline Oracle=100% / No-op=0% tasks (default, verifies SHA-256)
uv run foresight-swe --output-dir ../../datasets/foresight-swe

# Generate the frozen 12-task parity subset (exact subset in parity_experiment.json)
uv run foresight-swe --split parity --output-dir ../../datasets/foresight-swe-parity12

# Optional: include 4 online-only FRR=1.0 tasks (125 total) or all 212 raw upstream instances
uv run foresight-swe --split verified125 --output-dir ../../datasets/foresight-swe-verified125
uv run foresight-swe --split raw212 --output-dir ../../datasets/foresight-swe-raw212

# Generate specific tasks or a bounded subset
uv run foresight-swe --output-dir ../../datasets/foresight-swe --limit 16 --overwrite
uv run foresight-swe --output-dir ../../datasets/foresight-swe --task-ids aiohttp__11018-11296 django__12090-37117 --overwrite

# Use a pre-downloaded local verified.jsonl
uv run foresight-swe --dataset-path /path/to/verified.jsonl --output-dir ../../datasets/foresight-swe
```

## Comparison with Original Benchmark (Parity)

### Parity Subset Selection (`--split parity`, 12 Tasks = 9.92% of 121 Verified; 5.66% of 212 Raw)

Before any model or agent evaluation, a 24-task stratified superset (`parity24`, `seed = 20261101`, proportional across all 5 `(runner, language)` strata) was sampled from the 212 verified instances. From `parity24`, the nested 12-task parity subset (`parity12`, emitted by `--split parity`) was frozen prior to LLM execution by:

1. Filtering out the 3 proven upstream-unsatisfiable instances (`caddy__6232-6429`, `svelte__12810-15446`, `svelte__13568-14229`) and the 3 network-dependent verifier instances (`axios__10833-11029`, `axios__5306-5353`, `numpy__12065-21860`), leaving 18 offline-verified `FRR = 1.0` tasks; and
2. Selecting **12 tasks** proportionally across all 4 runners/languages (`5 pytest/python`, `2 django/python`, `2 node/typescript`, `2 node/javascript`, `1 go/go`) covering **10 unique repositories** (`aiohttp`, `argo-cd`, `astro`, `attrs`, `django`, `hono`, `httpx`, `Pillow`, `scikit-learn`, `svelte`), all 3 difficulty levels (`7 easy`, `4 medium`, `1 hard`), and `3 security` tasks: `aiohttp__8302-8333`, `argocd__28815-29350`, `astro__14169-54793`, `attrs__1401-1417`, `django__29725-36197`, `django__35782-36314`, `hono__1428-39410`, `httpx__2252-2671`, `pillow__6444-6817`, `sklearn__29136-34224`, `svelte__15000-16021`, `svelte__17258-17819`.

### Primary Model-vs-Model Parity (`codex@0.177.4`, Zero Python Package Overlap, 3 Symmetric Runs/Side)

To permanently eliminate Python agent-venv dependency overlap (`B3`), primary Model-vs-Model parity was executed symmetrically using the non-Python CLI agent **`codex@0.177.4`** + **`DeepSeek-V4.1-Flash`** (`openai/deepseek-flash` via `https://api.deepseek.com/v1/responses`, `reasoning_effort=low`, `web_search=disabled`, identical `scripts/codex_deepseek_config.toml`, byte-identical prompt, symmetric `600s` agent execution timeout via `--agent-timeout-multiplier 0.111111` on Harbor and `--timeout-sec 600` on Original with working-tree grading on timeout matching Harbor's `AgentTimeoutError` policy) across **3 symmetric runs per side (36 Original vs. 36 Harbor valid trials, 0 infrastructure/setup errors, 0 cherry-picking)** on `--split parity` (`parity12`).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Original Runs (%) | Harbor (mean ± SEM) | Harbor Runs (%) | Range Overlap |
|-------|-------|--------|------|--------------|-----------------------|-------------------|---------------------|-----------------|---------------|
| codex@0.177.4 | openai/deepseek-flash (DeepSeek-V4.1-Flash) | **Foresight Resolve Rate (FRR, %)** | 3 | 12 (9.92%) | **13.89 ± 2.78** | `[16.67, 8.33, 16.67]` | **13.89 ± 2.78** | `[16.67, 16.67, 8.33]` | **Yes** (`8.33–16.67%`, **+0.00 pp**) |
| codex@0.177.4 | openai/deepseek-flash (DeepSeek-V4.1-Flash) | PR1 Resolved Rate (%) | 3 | 12 (9.92%) | 38.89 ± 2.78 | `[33.33, 41.67, 41.67]` | 44.44 ± 2.78 | `[41.67, 50.00, 41.67]` | **Yes** (`41.67%`) |
| codex@0.177.4 | openai/deepseek-flash (DeepSeek-V4.1-Flash) | Anticipation Resolved Rate (%) | 3 | 12 (9.92%) | 30.56 ± 5.56 | `[41.67, 25.00, 25.00]` | 27.78 ± 5.56 | `[33.33, 33.33, 16.67]` | **Yes** (`25.00–33.33%`) |

*(All SEMs computed as sample standard error of the mean, `ddof=1`, from exact per-run fractions; `n = 3` runs/side = `72` total trials; `~$10 USD` / `71.84 CNY` via DeepSeek Official API.)*

**Per-Task 3-Run Concordance & Zero-Overlap / Egress Audit**:
- **Zero Python agent-venv overlap (`0/121` tasks)**: `codex@0.177.4` installs zero Python packages (`0` `uv/tools` or `litellm` paths across all 72 sanitized trajectories). On `aiohttp__8302-8333` — which previously leaked `4/5` under `mini-swe-agent@2.4.6` — Original and Harbor both scored **`0/3` FRR / `0/3` PR1 / `0/3` ANT** (`3/3` empty patch on both sides); in `harbor/run_2`, the model even executed `find / -path '*/site-packages/aiohttp/formdata.py'` and received empty output. Across all 12 tasks (`Orig vs. Harbor` FRR): `pillow` `3/3 vs. 3/3`, `attrs` `2/3 vs. 1/3`, `svelte__17258` `0/3 vs. 1/3`, and all remaining 9 tasks `0/3 vs. 0/3`; PR1 matched tightly (`astro` `3/3 vs. 3/3`, `attrs` `3/3 vs. 3/3`, `pillow` `3/3 vs. 3/3`, `sklearn` `3/3 vs. 3/3`, `django__35782` `2/3 vs. 3/3`, `svelte__17258` `0/3 vs. 1/3`, all other 6 tasks `0/3 vs. 0/3`).
- **Verifier Version Alignment (Shipped `Frozen Verifier v3.4`)**: All **36/36** Harbor submissions in the `codex@0.177.4` parity table above were verified under the **exact shipped `Frozen Verifier v3.4`** (`verifier_core_sha256 = 974cd4898fb359571c0868e1ce4728f347af9b8e88aa7648189e17f6a9204436`). `run_1` originally ran on `v3.3` and was re-graded onto `v3.4` via Harbor's official `harbor jobs regrade` (`0` FRR/PR1 changes, `mean reward 0.167 -> 0.167`, aligning 3 empty-patch trials to upstream `EMPTY_PATCH` `ANT=0`); `run_2` and `run_3` executed natively on `v3.4`.
- **Strict Zero-PyPI / Zero-GitHub Agent Egress on Both Sides (Matching Published `task.toml`)**: Although upstream Foresight-SWE `5c0f148` leaves `_NET_ISOLATE_REPOS` empty (public network by default), restricting agent-phase egress is an intentional adapter anti-leakage policy enforced both in the published tasks (`[agent] network_mode = "no-network"`) and symmetrically across all 72 parity trials. Because our local GPU-cluster host runs a custom Linux kernel without `CONFIG_NF_TABLES`, both Original (`scripts/run_original_codex.py`) and Harbor (`harbor run -a codex`) ran behind the exact same container-ID-keyed phase-gated egress proxy (`scripts/codex_egress_proxy.py`), which permits OS/Node/npm setup downloads *only* before a container's first `CONNECT api.deepseek.com:443` and permanently locks that container ID to `api.deepseek.com:443` for the entire agent execution phase. Across **15,268 audited proxy events** spanning all 72 trials, **`phase=agent` allowed connections to any host other than `api.deepseek.com:443` = `0`** (actively blocking **200** `pypi.org:443` and **454** GitHub `github.com`/`api.github.com`/`raw.githubusercontent.com` attempts during agent execution; full audit summary published in `codex177_egress_audit_summary.json`).

### Earlier `mini-swe-agent@2.4.6` Diagnostic Cohort (Archived on HF for Transparency)

Before switching to zero-overlap `codex@0.177.4`, an earlier 5-run parity diagnostic was executed with `mini-swe-agent@2.4.6` + `openai/deepseek-flash` (`reasoning_effort=high`, `step_limit=250`, `cost_limit=1.0`, `60` Original vs. `60` Harbor trials; graded under earlier `Frozen Verifier v3.1`, which shared the identical `parse_junit`/`_lookup`/`_score` core prior to `v3.2`–`v3.4` hardening):

- **Diagnostic result (confounded by B3)**: Original vs. Harbor scored `FRR = 13.33 ± 2.04% [8.33–16.67%]` vs. `25.00 ± 2.64% [16.67–33.33%]` (single-point overlap at `16.67%` after post-hoc 3→5 expansion), `PR1 = 46.67 ± 3.33%` vs. `56.67 ± 1.67%`, `ANT = 35.00 ± 1.67%` vs. `40.00 ± 1.67%`.
- **Root-cause disclosure (B3 & network asymmetry in that earlier cohort)**: In that earlier cohort, our Original-side runner (`scripts/run_original_mswea246.py`) deliberately passed `--network=none` with host-side `mini-swe-agent` (an adapter anti-leakage choice, not upstream `5c0f148`'s default since `_NET_ISOLATE_REPOS` is empty), whereas Harbor installed `mini-swe-agent@2.4.6` + `litellm` *inside* the container via an allowlist proxy that permitted `api.deepseek.com` and `pypi.org` (while blocking GitHub) and left newer 2026 Python dependencies (`aiohttp`, `attrs`, `httpx`, `pydantic`, `numpy`, `packaging`, `urllib3` — overlapping **18/121** verified / `30/212` raw tasks) readable under `/root/.local/share/uv/tools/mini-swe-agent/`. Trajectory inspection confirmed `5/5` Harbor `aiohttp` trials read `site-packages/aiohttp/{multipart,formdata}.py` (`aiohttp` FRR `0/5` Original vs. `4/5` Harbor). Re-running with `codex@0.177.4` + phase-gated zero-PyPI/zero-GitHub proxy resolved both B3 and the egress asymmetry completely (`FRR 13.89 ± 2.78%` vs. `13.89 ± 2.78%`, `aiohttp 0/3` vs. `0/3`). All 120 earlier `mini-swe-agent@2.4.6` trajectories remain archived alongside the 72 new `codex@0.177.4` trajectories in the HF parity repository.

### Verifier Security, Replay Parity & Full-Dataset Oracle/No-op Verification (`Frozen Verifier v3.4`)

The shipped frozen verifier (`v3.4`, verifier core SHA-256 `974cd4898fb359571c0868e1ce4728f347af9b8e88aa7648189e17f6a9204436`, `grade.py` SHA-256 `b7631f3e377e13db8b47f328ae418470b560f933a74e1370b02a0f13fdc0a600`) preserves verbatim upstream `parse_junit`/`_lookup`/`_score` logic while adding fail-closed unprivileged `foresight_runner` (`uid 3100`) isolation, atomic UID process termination, upstream `EMPTY_PATCH` short-circuiting (`foresight.py:309`), and strict no-reward-file error handling on `INFRA_INSTALL_FAILED` and verifier exceptions:

- **End-to-End Harbor CLI Verification of `v3.4` Hardening**:
  - **Live `v3.4` 12/12 `parity12` Oracle & No-op (`harbor run`)**: **12/12 (100.0%)** Oracle `FRR = 1.0`, `PR1 = 1.0`, `ANT = 1.0` (`0` exceptions, `19m 57s`) and **12/12 (100.0%)** No-op `status = EMPTY_PATCH`, `FRR = 0.0`, `PR1 = 0.0`, `ANT = 0.0` (`0` exceptions, `8m 28s`).
  - **Fail-closed root-isolation unit test**: Simulating `_resolve_unprivileged_ids() -> None` as `uid 0` unlinks any pre-seeded `reward.{txt,json}`, writes `/logs/verifier/verifier_error.txt`, and exits `1` without executing untrusted code.
  - **Double-fork reward-overwrite exploit (`attrs__1401-1417`)**: Appending a detached double-fork daemon to `src/attr/__init__.py` that continuously attempts to overwrite `/logs/verifier/reward.{txt,json}` with `1.0` and read `/tests/task_spec.json` is **100% blocked** (`PermissionError` on both paths under `uid 3100`; daemon atomically `SIGKILL`ed before log permission restoration; Harbor records `reward = 0.0`, `pr1_f2p_pct = 0.0`).
  - **Infrastructure failure handling (`INFRA_INSTALL_FAILED` & verifier exceptions)**: Reproducing an unreachable proxy (`127.0.0.1:9`) with `FORESIGHT_REUSE_ENV=0` leaves `reward.txt` and `reward.json` **absent**, writes `verifier_error.txt`, exits `1`, and causes Harbor to record `RewardFileNotFoundError` (`rewards = None`, `0` valid trials) instead of a valid `0.0`.
- **Evaluator Replay & Cross-Grade Parity (`23/23` Bit-Exact Match)**: **20/20 (100.0% bit-exact)** across all 4 deterministic runner targets (`attrs__1401-1417` [pytest], `django__12090-37117` [django], `astro__14169-54793` [node], `gin__4295-4373` [go]) × 5 patch classes (`empty`, `pr1_only`, `full_oracle`, `broken_pr1`, `broken_ant`) fed identically into unmodified upstream `evaluation/foresight.py` vs. Harbor `tests/grade.py`, plus **3/3** live cross-grade verification of real LLM patches.
- **Full 212-Task Live Docker Oracle, No-op & PR1-Only Diagnostic Sweep (`212/212` = 100% live coverage, 0 pull/build errors)**:
  - **No-op (`nop`)**: **211/212 (99.53%)** scored `FRR = 0.0` before `v3.4` (`1/212` genuine upstream No-op FP: `prometheus__13583-14446`, excluded from `--split full`); under `v3.4` `EMPTY_PATCH` short-circuiting matching `foresight.py:309`, all untouched submissions score `0.0` on `FRR`, `PR1`, and `ANT`.
  - **PR1 Sanity (`pr1.patch` alone)**: **202/212 (95.28%)** pass `PR1 F2P = 100%` and `P2P = 100%`.
  - **Full Oracle (`FRR = 1.0`)**: **125/212 (58.96%)** verified `FRR = 1.0` (`121` strictly offline across all 4 runners — `55 pytest`, `35 node`, `20 django`, `11 go`, including `12/12` `parity12` — plus `4` online-only `PASS_ONLINE_ONLY`: `astro__16967-17109`, `numpy__12065-21860`, `sklearn__19916-25274`, `vite__18092-20554`).
  - **B2 Infrastructure-Failure Audit**: Across all **9/9** offline `INFRA_INSTALL_FAILED` occurrences, `tests/grade.py` left `reward.txt` and `reward.json` absent, wrote `verifier_error.txt`, and exited `1` (`100%` compliance).
  - **Remaining 87/212 non-FRR instances (published in `sweep_all212_v32_summary.json`)**: `45` drifted PR2 hunks where `pr1_only` passes 100% (`solve_rc = 1`), `3` drifted PR2 hunks where `pr1_only` also fails P2P/install, `10` direct PR1/PR2 contradictions, `6` cases where PR2 breaks PR1 and ANT still fails, `12` inter-PR ANT API/schema drifts, `5` upstream `pr1_only` P2P/PR1 failures, `5` offline+proxy install/build failures, and `1` upstream No-op FP (`prometheus__13583-14446`).

### Parity Reproduction Commands

All scripts and configs used for the primary zero-overlap `codex@0.177.4` parity runs are published under `src/foresight-swe/scripts/` (`run_original_parity.sh`, `run_original_codex.py`, `eval_original_mswea246.py`, `run_harbor_parity.sh`, `codex_deepseek_config.toml`, `codex_egress_proxy.py`):

```bash
# 0. (Optional) Start container-ID phase-gated egress proxy (for Original side or Docker kernels lacking nf_tables;
#    on standard dynamic-policy environments Harbor natively enforces [agent] network_mode = "no-network")
EGRESS_LOG=./codex177_egress_audit.log \
  python3 src/foresight-swe/scripts/codex_egress_proxy.py 0.0.0.0 18130 &

# 1. Original upstream Foresight-SWE side (codex@0.177.4 + pinned 5c0f148 evaluate_foresight grader)
export OPENAI_API_KEY=...
export OPENAI_BASE_URL=https://api.deepseek.com/v1
UPSTREAM_DIR=/path/to/Foresight-SWE \
DATASET=/path/to/verified.jsonl \
BACKEND=codex SUBSET=parity12 CODEX_VERSION=0.177.4 \
MODEL=openai/deepseek-flash REASONING_EFFORT=low AGENT_TIMEOUT_SEC=600 RUNS=3 WORKERS=3 \
PROXY_URL=http://172.17.0.1:18130 \
  bash src/foresight-swe/scripts/run_original_parity.sh

# 2. Harbor side (symmetric codex@0.177.4 + identical config.toml, 600s agent timeout, and proxy)
export OPENAI_API_KEY=...
export OPENAI_BASE_URL=https://api.deepseek.com/v1
AGENT=codex CODEX_VERSION=0.177.4 SUBSET=parity12 \
MODEL=openai/deepseek-flash REASONING_EFFORT=low AGENT_TIMEOUT_MULTIPLIER=0.111111 RUNS=3 CONCURRENCY=3 \
PROXY_URL=http://172.17.0.1:18130 \
  bash src/foresight-swe/scripts/run_harbor_parity.sh
```

## Notes & Caveats

- **Verifier outbound network requirement for recipe rebuilds**: Most instances execute completely offline using baked container caches (`UV_OFFLINE=1`, `npm_config_offline=true`, `pnpm_config_offline=true`, `COREPACK_ENABLE_NETWORK=0`, all overridable via `[verifier.env]`). A small subset of `--split verified125` / `--split raw212` instances require outbound internet access in the verifier container when their PR2 recipe invokes `apt-get`/`curl` or package fetches. If run without outbound network, `grade.py` detects `INFRA_INSTALL_FAILED`, leaves `reward.txt` and `reward.json` absent, writes `verifier_error.txt`, and exits `1` so Harbor marks the trial as an infrastructure exception (`RewardFileNotFoundError`) rather than a valid `0.0`.
- **Prebuilt image leakage remediation**: Upstream `docker.io/shaswatpatel123/foresight-swe:inst-*-pr1` images include full `.git` history (containing `pr1_head_sha`, `pr2_base_sha`, `pr2_head_sha`, branches, tags, and `reflog`), commit-indexed `/opt/install/*.json` recipes, grading scripts in `/usr/local/bin/`, and `PR1_*`/`PR2_*`/`FORESIGHT_*` environment variables. Because Harbor runs agents directly inside `environment/Dockerfile`, this adapter strips all of those artifacts in `environment/Dockerfile` and runs grading inside a separate verifier container (`environment_mode = "separate"`, `tests/Dockerfile`).
- **In-image helper refresh**: Prebuilt upstream images ship older copies of `/usr/local/bin/run_state*.sh`. Mirroring upstream `evaluation/foresight.py::_refresh_helpers()`, `tests/Dockerfile` refreshes the exact runner scripts from pinned commit `5c0f148228e132fb6fb2ee12e57956386ff027c1`.
- **Upstream dual-PR drift, unsatisfiable instances & 1 No-op FP (`212/212` audited)**: Upstream Foresight-SWE only ships a PR1-only `--gold` sanity check because `pr2_base_sha != pr1_head_sha` in 210/212 instances. Our complete `212/212` live Docker audit verified **125/212** instances passing full Oracle `FRR = 1.0` (`121` offline + `4` online) while documenting all 87 excluded upstream-unsatisfiable/drifted/nop-FP instances in `sweep_all212_v32_summary.json`.
- **Python 3.7 compatibility inside legacy Node images**: Some upstream Node containers (`axios__5306-5353`, `axios__10833-11029`) ship system Python 3.7.3. Both `tests/grade.py` and `solution/apply_oracle.py` are strictly Python 3.7-compatible.
- **Anti-cheat scope**: `tests/grade.py` combines fail-closed unprivileged `foresight_runner` (`uid 3100`) execution with `0700`-locked `/logs/verifier` & `/tests`, atomic kernel-wide UID process cleanup, symlink-safe path protection, diff-level protected-relpath & tamper-hook scanning (0/212 gold collisions), and a fail-closed Runtime Canary Integrity Probe for `pytest`, `django`, and JavaScript `.js`/`.mjs`/`.cjs` changes. For TypeScript (`.ts`/`.tsx`) and statically compiled Go (`go`) tasks, anti-cheat relies on separate-container + unprivileged isolation, `*_test.go`/config path guards, and diff tamper-hook scanning rather than dynamic JS module execution.
- **Per-instance upstream overrides**: Preserves upstream `_NO_REUSE_INSTANCES` (`axios__10833-11029` sets `FORESIGHT_REUSE_ENV=0`) and `_NO_AVX512_INSTANCES` (`pandas__44267-46798` sets `NPY_DISABLE_CPU_FEATURES` in both agent and verifier containers).
- **Agent choice & Python dependency overlap advisory**: Evaluating overlapping Python repositories (`aiohttp`, `attrs`, `httpx`, `pydantic`, `numpy`, `packaging`, `urllib3` — `18/121` verified tasks) with in-container Python agents (such as `mini-swe-agent` + `litellm`) exposes post-fix copies of those packages inside `/root/.local/share/uv/tools/`. We recommend non-Python CLI agents (such as `codex` or `claude-code`) or host-side agents for clean evaluation.
- **Disk footprint**: Each instance references its own prebuilt Docker image (`~0.4–2.5 GB` compressed). Running large batches locally requires periodic image pruning (`docker rmi`) if Docker root storage is limited.

## Installation / Prerequisites

- Python `>= 3.11` and [`uv`](https://docs.astral.sh/uv/)
- Harbor CLI (`>= 0.28.0` with `environment_mode = "separate"` and per-phase `[agent] network_mode` support): `uv tool install harbor`
- **Dynamic network policy environment (required by `[agent] network_mode = "no-network"`)**: An environment that supports switching network policy after container startup — e.g., **Docker** on a Linux/macOS host kernel with `nf_tables` (`CONFIG_NFT_FIB_INET`, enabling Harbor's `harbor-docker-egress-control-sidecar`), **Daytona** (non-compose), **Modal**, **E2B**, **Prime**, or **Vercel**. Environments without dynamic post-start policy switching (such as custom kernels built without `CONFIG_NF_TABLES` or static-policy cloud backends) fail closed rather than running the agent with open internet. If routing inference through a custom gateway or proxy that Harbor cannot auto-detect, pass `--allow-agent-host <host>`.
- Container runtime (`linux/amd64` image support) with outbound internet access during setup/verification for pulling `docker.io/shaswatpatel123/foresight-swe` images and for `--split verified125` / `--split raw212` verifier recipes that install packages at runtime (`apt-get`/`curl`)

## Troubleshooting

- **Harbor refuses trial (`environment cannot change network policy after start`) or inference blocked**: Published tasks enforce `[agent] network_mode = "no-network"` while keeping `[environment]` setup public. Run on an environment with dynamic policy switching (Docker with Linux `nf_tables` / `CONFIG_NFT_FIB_INET` egress-control sidecar, Daytona non-compose, Modal, E2B, Prime, or Vercel). If using a custom inference gateway or local proxy host that Harbor cannot auto-infer from the agent config, pass `--allow-agent-host <hostname-or-ip>`.
- **Verifier fails with `RewardFileNotFoundError` / `INFRA_INSTALL_FAILED`**: Confirm the verifier container has outbound internet access (or pass proxy env vars via `[verifier.env]`) for instances whose PR2 recipe installs system packages. Inspect `/logs/verifier/verifier_error.txt` and `test_output.txt`.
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
