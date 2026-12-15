# Foresight-SWE Adapter

## Overview

This adapter converts [Foresight-SWE](https://github.com/shaswatpatel123/Foresight-SWE) (`arXiv:2611.01181`) into Harbor tasks with strict separate-container verification (`environment_mode = "separate"`). From the **212 upstream `verified.jsonl` dual-PR instances**, our full `212/212` live Docker audit under Frozen Verifier `v3.2` isolates the **121 strictly offline-verified instances** (default `--split full`, across **30 open-source repositories**, all **4 programming languages** [`python`, `javascript`, `typescript`, `go`], and all **4 upstream test runners** [`pytest`, `django`, `node`, `go`]) where **121/121 (100.0%) pass full Oracle `FRR = 1.0` strictly offline** and **0/121 (0.0%) pass No-op**. The 4 additional online-only `FRR = 1.0` instances are available via `--split verified125`, and all 212 unmodified upstream records remain accessible via `--split raw212`.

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
  - `tests/Dockerfile` starts from the pristine prebuilt upstream image, creates a dedicated unprivileged `foresight_runner` user (`uid 3100`, compatible with Docker and rootless Podman user-namespace UID maps), refreshes the exact pinned `5c0f148` runner scripts (`run_state*.sh`, `*_to_junit.py`, `*_run_tests.sh`), locks `/tests` to `0700 root:root`, and executes `tests/grade.py` without exposing any future commits or test files to the agent container.
- **Verbatim Upstream Runner & Scoring Fidelity**:
  - Reproduces upstream `minisweagent/evaluation/foresight.py` (`parse_junit`, `_lookup`, `_score`, `_run_overlay`, `evaluate_foresight`) across all 4 runners (`pytest`, `django`, `node`, `go`), including per-instance upstream overrides (`FORESIGHT_REUSE_ENV=0` for `axios__10833-11029` and `NPY_DISABLE_CPU_FEATURES` for `pandas__44267-46798`) and dynamic `[verifier].timeout_sec` (`5400s–19200s`) exceeding internal PR1+ANT overlay budgets.
  - **Clean Infrastructure vs. Agent-Failure Separation**: On upstream installer failures (`INFRA_INSTALL_FAILED` — `run_state*: INSTALL FAILED` with empty JUnit XML, or trusted system-package pre-install failure) or verifier-internal exceptions, `tests/grade.py` and `tests/test.sh` leave `/logs/verifier/reward.txt` and `/logs/verifier/reward.json` **absent**, write `/logs/verifier/verifier_error.txt`, and exit `1` so Harbor records `RewardFileNotFoundError` rather than silently scoring an infrastructure error as a valid `0.0`. Genuine agent failures (including agent-caused empty JUnit, test failures, timeouts, or anti-cheat blocks) still emit valid `0.0` rewards.
  - Records primary `reward = frr` in `/logs/verifier/reward.txt` and detailed sub-metrics (`frr`, `pr1_resolved`, `pr1_f2p_resolved`, `no_regressions`, `anticipation_resolved`, `pr1_f2p_pct`, `p2p_pct`, `anticipation_f2p_pct`) in `/logs/verifier/reward.json`.
- **Verified Rebased Oracle Solutions (`src/foresight_swe/oracle_patches/`)**:
  - Because `pr2_base_sha != pr1_head_sha` in 210/212 upstream instances, mechanically stacking `pr2.patch` onto `base_commit + pr1.patch` drifts on a subset of tasks. For the 6 drifted Parity24 tasks that are genuinely solvable at `base_commit` (`axios__10833-11029`, `hono__1428-39410`, `httpx__2252-2671`, `numpy__12065-21860`, `pillow__6444-6817`, `svelte__17258-17819`), the adapter ships verified, source-only rebased combined oracle patches applied strictly via `git apply` against the unmodified Frozen Verifier.
- **Defense-in-Depth Anti-Cheat & Privilege Isolation (`Frozen Verifier v3.2`)**:
  - **Unprivileged test/canary execution + atomic process cleanup**: Any trusted system-package commands (`apt-get`, `corepack`, `npm install -g`) in image-baked `/opt/install/*.json` recipes execute in `/tmp` *before* untrusted agent code is unpacked. All test overlays (`run_state*.sh`) and runtime canaries then execute strictly as unprivileged `foresight_runner` (`uid 3100`) while `/logs/verifier`, `/logs/artifacts`, and `/tests` are locked to `0700` (non-writable and non-readable by `foresight_runner`). Immediately after each overlay and canary subprocess, `grade.py` atomically `SIGKILL`s every process owned by the runner UID (`fork -> setuid(runner_uid) -> kill(-1, SIGKILL)` plus `/proc` UID sweep) before reading the per-run random JUnit XML path from disk, restoring `/logs/verifier` permissions, and writing `reward.{txt,json}` as `root`. This blocks double-fork daemon reward-overwrite attacks and stdout JUnit-marker spoofing.
  - **Submission sync & harness protection**: Applies deletions before extraction, rejects symlink-ancestor writes and escaping symlinks, re-checks resolved paths under `/testbed`, and blocks/reverts unauthorized test-harness hijack surfaces (`conftest.py`, `sitecustomize.py`, `usercustomize.py`, `*.pth`, `pytest.ini`, `tests/runtests.py`, `tests/test_sqlite.py`, `*_test.go`, new JS/TS runner configs) — verified 0/212 collisions with Foresight-SWE gold patches.
  - **Fail-closed Runtime Canary Integrity Probe**: Executes mandatory-fail canary tests (Python 3.7+ compatible across `pytest`, `django`, and `node` JS files) plus 0/212-collision diff tamper-hook and protected-relpath scanning whenever tests report 100% pass, defeating in-source test-framework monkey-patching (e.g., overriding `TestReport.from_item_and_call`, `unittest.TestResult`, or `os._exit(1)` crash evasion). Verified 0% false negatives even on `pytest-dev/pytest` itself (`pytest__10758-11041` passes `FRR = 1.0`).
- **Deterministic Task Generation & Aligned Parity Splits**:
  - Deterministic registry-safe task IDs (`<repo>-<pr1>-<pr2>`) with `--split full|parity|verified125|raw212`, `--limit`, `--task-ids` (fails loudly on unknown IDs), `--overwrite`, and `--dataset-path`.
  - `--split full` (default) emits the **121 strictly offline-verified** tasks (`100%` Oracle `FRR = 1.0`, `0%` No-op FP); `--split parity` emits the exact **12-task** subset (`parity12`, `9.92%` of 121) evaluated in `parity_experiment.json`; `--split verified125` adds the 4 online-only `FRR = 1.0` tasks; `--split raw212` emits all 212 unmodified upstream instances.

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
        ├── Dockerfile            # Pristine separate verifier image (unprivileged foresight_runner + pinned 5c0f148 helpers)
        ├── test.sh               # Separate verifier entry script (no fallback 0.0 on infra/verifier errors)
        ├── grade.py              # Verbatim upstream JUnit grader + unprivileged isolation + fail-closed anti-cheat (Py3.7+)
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

### Model-vs-Model Parity (Frozen 12-Task Stratified Subset, 5 Symmetric Runs/Side)

Model-vs-model parity was executed symmetrically using **`mini-swe-agent@2.4.6`** (`litellm 1.113`, `step_limit=250`, `cost_limit=1.0`, `reasoning_effort="high"`, byte-identical 4,458-byte prompt, exact published `scripts/harbor_mswea_override.yaml` and `scripts/deepseek_flash_registry.json`) + **`DeepSeek-V4.1-Flash`** (`openai/deepseek-flash` via `https://api.deepseek.com/v1`) across **5 symmetric runs per side (60 Original vs. 60 Harbor valid trials, 0 infrastructure errors, 0 cherry-picking)** on `--split parity` (`parity12`). Both sides enforced zero GitHub egress (`--network=none` on Original Docker containers; allowlist egress proxy blocking `github.com`/`raw.githubusercontent.com`/`api.github.com` on Harbor).

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Original Runs (%) | Harbor (mean ± SEM) | Harbor Runs (%) | Range Overlap |
|-------|-------|--------|------|--------------|-----------------------|-------------------|---------------------|-----------------|---------------|
| mini-swe-agent@2.4.6 | openai/deepseek-flash (DeepSeek-V4.1-Flash) | **Foresight Resolve Rate (FRR, %)** | 5 | 12 (9.92%) | **13.33 ± 2.04** | `[16.67, 16.67, 16.67, 8.33, 8.33]` | **25.00 ± 2.64** | `[25.00, 25.00, 25.00, 33.33, 16.67]` | **Yes** (`16.67%`) |
| mini-swe-agent@2.4.6 | openai/deepseek-flash (DeepSeek-V4.1-Flash) | PR1 Resolved Rate (%) | 5 | 12 (9.92%) | 46.67 ± 3.33 | `[41.67, 50.00, 58.33, 41.67, 41.67]` | 56.67 ± 1.67 | `[58.33, 58.33, 58.33, 58.33, 50.00]` | **Yes** (`50.00–58.33%`) |
| mini-swe-agent@2.4.6 | openai/deepseek-flash (DeepSeek-V4.1-Flash) | Anticipation Resolved Rate (%) | 5 | 12 (9.92%) | 35.00 ± 1.67 | `[33.33, 33.33, 33.33, 41.67, 33.33]` | 40.00 ± 1.67 | `[41.67, 33.33, 41.67, 41.67, 41.67]` | **Yes** (`33.33–41.67%`) |

**Disclosure on Run-Count Expansion (3 → 5 Runs/Side)**:
- After the initial 3 symmetric runs per side (`[16.67, 16.67, 16.67]` Original vs. `[25.00, 25.00, 25.00]` Harbor), PR1 Resolved and Anticipation Resolved overlapped while FRR did not (`frr_range_overlap: false`). The symmetric expansion to `n = 5` runs/side (adding Runs 4–5 under identical hyperparameters and scripts) was decided **after observing the 3-run FRR result**. All 5 runs on both sides are reported above without exclusion; combined 5-run FRR ranges overlap at `16.67%` (note that Runs 1–3 alone and Runs 4–5 alone `[8.33, 8.33]` vs. `[33.33, 16.67]` each fail to overlap individually).

**Forensic & Cross-Grading Audits (23/23 Bit-Exact Evaluator Agreement)**:
- **Live cross-grade verification (`3/3` bit-exact)**: Submitting Harbor's passing `aiohttp__8302-8333` (`run_2`) and `svelte__17258-17819` (`run_1`) patches and failing `pillow__6444-6817` (`run_1`) patch directly into unmodified upstream `evaluate_foresight` reproduced Harbor's exact `FRR`/`PR1`/`ANT` verdicts (`3/3` match), complementing the `20/20` deterministic Replay Parity below (**`23/23` total bit-exact match**).
- **Per-task audit & Harbor in-container agent-venv package overlap**: Across the remaining 11/12 tasks excluding `aiohttp__8302-8333`, Original and Harbor scored `14.55 ± 2.23% [9.09%, 18.18%]` vs. `20.00 ± 3.40% [9.09%, 27.27%]` on FRR (Harbor solved more on `aiohttp` 0→4, `svelte__17258` 0→2, `attrs` 0→1, `svelte__15000` 0→1, and fewer on `pillow` 3→2). On `aiohttp__8302-8333` (`0/5` Original vs. `4/5` Harbor), unlike upstream Foresight-SWE (which runs `mini-swe-agent` on the host with `--network=none`), Harbor installs `mini-swe-agent@2.4.6` + `litellm` inside the task container (`/root/.local/share/uv/tools/mini-swe-agent/`), placing newer 2026 copies of `litellm` Python dependencies (`aiohttp`, `attrs`, `httpx`, `pydantic`, `numpy`, `packaging`, `urllib3` — spanning **18/121** verified tasks (`30/212` raw), including `pydantic` tasks) on disk inside the agent container. Uploaded sanitized Harbor trajectories confirm that DeepSeek-V4.1-Flash located and read `site-packages/aiohttp/{multipart,formdata}.py` from Harbor's agent virtualenv in `5/5` Harbor `aiohttp` trials despite `0` GitHub egress. All 12 tasks are retained unmodified in the primary table above.
- **Harness-version diagnostic**: An earlier 36-trial Original baseline with upstream's vendored `mini-swe-agent 1.9.1` (`litellm 1.80.0`) scored `FRR = 13.89 ± 2.78%` (`[8.33%, 16.67%]`), `PR1 = 47.22 ± 2.78%`, `ANT = 30.56 ± 5.56%`, but `litellm 1.80.0` failed to discount DeepSeek prompt cache hits and triggered premature `cost_limit=1.0` stops (`LimitsExceeded`). Aligning both sides on `mini-swe-agent@2.4.6` + `litellm 1.113` via `scripts/run_original_mswea246.py` removed all harness/billing asymmetry.

### Verifier Security, Replay Parity & Full-Dataset Oracle/No-op Verification (`Frozen Verifier v3.2`)

The hardened frozen verifier (`v3.2`, verifier core SHA-256 `32073011ba12d74fa82e50337444d22f13dce42d27c780b640e4f3a5d8030911`) preserves 100% verbatim upstream `parse_junit`/`_lookup`/`_score` logic from `v3.1` while adding unprivileged `foresight_runner` (`uid 3100`) isolation, atomic UID process termination, and strict no-reward-file error handling on `INFRA_INSTALL_FAILED` and verifier exceptions:

- **End-to-End Harbor CLI Verification of `v3.2` Hardening**:
  - **Double-fork reward-overwrite exploit (`attrs__1401-1417`)**: Appending a detached double-fork daemon to `src/attr/__init__.py` that continuously attempts to overwrite `/logs/verifier/reward.{txt,json}` with `1.0` and read `/tests/task_spec.json` is **100% blocked** (`PermissionError` on both paths under `uid 3100`; daemon atomically `SIGKILL`ed before log permission restoration; Harbor records `reward = 0.0`, `pr1_f2p_pct = 0.0`).
  - **Infrastructure failure handling (`INFRA_INSTALL_FAILED` & verifier exceptions)**: Reproducing an unreachable proxy (`127.0.0.1:9`) with `FORESIGHT_REUSE_ENV=0` leaves `reward.txt` and `reward.json` **absent**, writes `verifier_error.txt`, exits `1`, and causes Harbor to record `RewardFileNotFoundError` (`rewards = None`, `0` valid trials) instead of a valid `0.0`. Corrupt-spec exceptions likewise unlink stale reward files and exit `1`.
  - **All-4-runner Harbor CLI sanity (`oracle` & `nop`)**: **5/5 `FRR = 1.0`** Oracle and **0/5 FP** No-op under `uid 3100` across `attrs__1401-1417` (`pytest`), `django__29725-36197` (`django`), `astro__14169-54793` (`node` pnpm/tsx), `svelte__17258-17819` (`node` vitest), and `argocd__28815-29350` (`go`).
- **Evaluator Replay Parity (`v3`/`v3.1`/`v3.2` unchanged scoring core)**: **20/20 (100.0% bit-exact match)** across all 4 deterministic runner targets (`attrs__1401-1417` [pytest], `django__12090-37117` [django], `astro__14169-54793` [node], `gin__4295-4373` [go]) × 5 patch classes (`empty`, `pr1_only`, `full_oracle`, `broken_pr1`, `broken_ant`) fed identically into unmodified upstream `evaluation/foresight.py` vs. Harbor `tests/grade.py`.
- **Full 212-Task Live Docker Oracle, No-op & PR1-Only Diagnostic Sweep (`v3.2`, `212/212` = 100% live coverage, 0 pull/build errors)**:
  - **No-op (`nop`)**: **211/212 (99.53%)** score `FRR = 0.0`. The sweep uncovered **1/212** genuine upstream No-op false positive: `prometheus__13583-14446` (`PR1 = 4/4`, `P2P = 93/93`, `ANT = 4/4` with zero edits at `base_commit`, because both `FAIL_TO_PASS` and `ANTICIPATION_FAIL_TO_PASS` evaluate the same WAL watcher timing test `TestRun_AvoidNotifyWhenBehind`).
  - **PR1 Sanity (`pr1.patch` alone)**: **202/212 (95.28%)** pass `PR1 F2P = 100%` and `P2P = 100%`.
  - **Full Oracle (`FRR = 1.0`)**: **125/212 (58.96%)** verified `FRR = 1.0` (`121` strictly offline across all 4 runners — `55 pytest`, `35 node`, `20 django`, `11 go`, including `12/12` `parity12` — plus `4` online-only `PASS_ONLINE_ONLY`: `astro__16967-17109`, `numpy__12065-21860`, `sklearn__19916-25274`, `vite__18092-20554`).
  - **B2 Infrastructure-Failure Audit**: Across all **9/9** offline `INFRA_INSTALL_FAILED` occurrences, `tests/grade.py` left `reward.txt` and `reward.json` absent, wrote `verifier_error.txt`, and exited `1` (`100%` compliance).
  - **Remaining 87/212 non-FRR instances (exact root-cause breakdown published in `sweep_all212_v32_summary.json`)**: `45` drifted PR2 hunks where `pr1_only` passes 100% (`solve_rc = 1`, e.g., `xarray__8991-10442`), `3` drifted PR2 hunks where `pr1_only` also fails P2P/install (`helm__31176-35205`, `svelte__10523-12345`, `vite__22642-23101`), `10` direct PR1/PR2 contradictions (`pr1_only = 100%`, adding PR2 passes ANT 100% while breaking PR1/P2P, e.g., `sqlglot__7151-7197`, `gitea__38039-38170`, `vuecore__11722-14327`), `6` cases where PR2 breaks PR1 and ANT still fails, `12` cases where PR1+P2P stay 100% while ANT fails due to inter-PR API/schema drift, `5` upstream `pr1_only` P2P/PR1 failures (`axios__5306-5353` live `google.com` P2P, `caddy__6232-6429`, `svelte__15844-17389`, `vuecore__11574-11629`, `prometheus__17469-17863`), `5` offline+proxy install/build failures (`axios__10833-11029`, `prometheus__18206-18845`, `sklearn__22002-22428`, `sklearn__32747-32828`, `vite__18422-19300`), and `1` upstream No-op FP (`prometheus__13583-14446`).

### Parity Reproduction Commands

All scripts and configs used for the symmetric `mini-swe-agent@2.4.6` runs are published under `src/foresight-swe/scripts/` (`run_original_parity.sh`, `run_original_mswea246.py`, `eval_original_mswea246.py`, `run_harbor_parity.sh`, `harbor_mswea_override.yaml`, `deepseek_flash_registry.json`):

```bash
# 1. Original upstream Foresight-SWE side (mini-swe-agent==2.4.6 agent + pinned 5c0f148 evaluate_foresight grader)
# Set SUBSET=parity24 to run the 24-task stratified superset instead of parity12.
export OPENAI_API_KEY=...
export OPENAI_BASE_URL=https://api.deepseek.com/v1
UPSTREAM_DIR=/path/to/Foresight-SWE \
DATASET=/path/to/verified.jsonl \
BACKEND=mini SUBSET=parity12 AGENT_VERSION=2.4.6 \
MODEL=openai/deepseek-flash REASONING_EFFORT=high STEP_LIMIT=250 COST_LIMIT=1.0 RUNS=5 WORKERS=2 \
  bash src/foresight-swe/scripts/run_original_parity.sh

# 2. Harbor side (symmetric mini-swe-agent@2.4.6 + identical override YAML & litellm registry)
# Set SUBSET=parity24 to run the 24-task stratified superset instead of parity12.
export OPENAI_API_KEY=...
export OPENAI_BASE_URL=https://api.deepseek.com/v1
AGENT=mini-swe-agent AGENT_VERSION=2.4.6 SUBSET=parity12 \
MODEL=openai/deepseek-flash REASONING_EFFORT=high STEP_LIMIT=250 COST_LIMIT=1.0 RUNS=5 CONCURRENCY=2 \
  bash src/foresight-swe/scripts/run_harbor_parity.sh
```

## Notes & Caveats

- **Verifier outbound network requirement for recipe rebuilds**: Most instances execute completely offline using baked container caches (`UV_OFFLINE=1`, `npm_config_offline=true`, `pnpm_config_offline=true`, `COREPACK_ENABLE_NETWORK=0`, all overridable via `[verifier.env]`). However, a small subset of upstream instances require outbound internet access in the verifier container when their PR2 recipe invokes `apt-get`/`curl` or package fetches (e.g., `axios__10833-11029` where upstream sets `FORESIGHT_REUSE_ENV=0` and runs NodeSource install, `numpy__12065-21860` where the PR2 recipe installs `llvm-17`/`clang-17`, and `vite__14521-19004`). If run without outbound network, `grade.py` detects `INFRA_INSTALL_FAILED`, leaves `reward.txt` and `reward.json` absent, writes `verifier_error.txt`, and exits `1` so Harbor marks the trial as an infrastructure exception (`RewardFileNotFoundError`) rather than a valid `0.0`.
- **Prebuilt image leakage remediation**: Upstream `docker.io/shaswatpatel123/foresight-swe:inst-*-pr1` images include full `.git` history (containing `pr1_head_sha`, `pr2_base_sha`, `pr2_head_sha`, branches, tags, and `reflog`), commit-indexed `/opt/install/*.json` recipes, grading scripts in `/usr/local/bin/`, and `PR1_*`/`PR2_*`/`FORESIGHT_*` environment variables. Because Harbor runs agents directly inside `environment/Dockerfile`, this adapter strips all of those artifacts in `environment/Dockerfile` and runs grading inside a separate verifier container (`environment_mode = "separate"`, `tests/Dockerfile`).
- **In-image helper refresh**: Prebuilt upstream images ship older copies of `/usr/local/bin/run_state*.sh`. Mirroring upstream `evaluation/foresight.py::_refresh_helpers()`, `tests/Dockerfile` refreshes the exact runner scripts from pinned commit `5c0f148228e132fb6fb2ee12e57956386ff027c1`.
- **Upstream dual-PR drift, unsatisfiable instances & 1 No-op FP (`212/212` audited)**: Upstream Foresight-SWE only ships a PR1-only `--gold` sanity check because `pr2_base_sha != pr1_head_sha` in 210/212 instances. Our complete `212/212` live Docker audit under Frozen Verifier `v3.2` verified **125/212** instances passing full Oracle `FRR = 1.0` (`121` offline + `4` online) and **211/212** passing No-op (`FRR = 0.0`), while identifying **1** upstream No-op false positive (`prometheus__13583-14446`), **48** drifted PR2 patch hunks (`solve_rc = 1`), **16** PR1/PR2 contradictions or regressions, **12** inter-PR ANT API drifts, **5** upstream `pr1_only` P2P/PR1 failures, and **5** offline+proxy install/build failures. The complete per-task JSON ledger (`sweep_all212_v32_summary.json`) is published alongside the parity artifacts.
- **Python 3.7 compatibility inside legacy Node images**: Some upstream Node containers (`axios__5306-5353`, `axios__10833-11029`) ship system Python 3.7.3. Both `tests/grade.py` and `solution/apply_oracle.py` are strictly Python 3.7-compatible.
- **Anti-cheat scope**: `tests/grade.py` combines unprivileged `foresight_runner` (`uid 3100`) execution with `0700`-locked `/logs/verifier` & `/tests`, atomic kernel-wide UID process cleanup, symlink-safe path protection, diff-level protected-relpath & tamper-hook scanning (0/212 gold collisions), and a fail-closed Runtime Canary Integrity Probe for `pytest`, `django`, and JavaScript `.js`/`.mjs`/`.cjs` changes. For TypeScript (`.ts`/`.tsx`) and statically compiled Go (`go`) tasks, anti-cheat relies on separate-container + unprivileged isolation, `*_test.go`/config path guards, and diff tamper-hook scanning rather than dynamic JS module execution.
- **Per-instance upstream overrides**: Preserves upstream `_NO_REUSE_INSTANCES` (`axios__10833-11029` sets `FORESIGHT_REUSE_ENV=0`) and `_NO_AVX512_INSTANCES` (`pandas__44267-46798` sets `NPY_DISABLE_CPU_FEATURES` in both agent and verifier containers).
- **Harbor in-container agent virtualenv package overlap**: Harbor installs Python agents (`mini-swe-agent@2.4.6` + `litellm`) inside the task container (`/root/.local/share/uv/tools/`), which introduces newer 2026 releases of `litellm` dependencies (`aiohttp`, `attrs`, `httpx`, `pydantic`, `numpy`, `packaging`, `urllib3` — covering **18/121** verified tasks (`30/212` raw)) on disk inside the agent container. During parity auditing, DeepSeek-V4.1-Flash read `aiohttp==3.14.5` from Harbor's agent virtualenv on `aiohttp__8302-8333` in 5/5 Harbor trials even under strict zero-GitHub egress (verified in the uploaded sanitized trajectories). Downstream leaderboard operators evaluating overlapping Python repos with in-container Python agents should be aware of this Harbor runtime artifact (or use non-Python/host-side agents where supported).
- **Disk footprint**: Each instance references its own prebuilt Docker image (`~0.4–2.5 GB` compressed). Running large batches locally requires periodic image pruning (`docker rmi`) if Docker root storage is limited.

## Installation / Prerequisites

- Python `>= 3.11` and [`uv`](https://docs.astral.sh/uv/)
- Harbor CLI (`>= 0.28.0` with `environment_mode = "separate"` support): `uv tool install harbor`
- Docker Engine or rootless Podman (`linux/amd64` container support) with outbound internet access for pulling `docker.io/shaswatpatel123/foresight-swe` images and for verifier recipes that install packages at runtime (`apt-get`/`curl`)

## Troubleshooting

- **Verifier fails with `RewardFileNotFoundError` / `INFRA_INSTALL_FAILED`**: Confirm the verifier container has outbound internet access (or pass proxy env vars via `[verifier.env]`) for instances whose PR2 recipe installs system packages (e.g., `axios__10833-11029`, `numpy__12065-21860`, `vite__14521-19004`). Inspect `/logs/verifier/verifier_error.txt` and `test_output.txt`.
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
