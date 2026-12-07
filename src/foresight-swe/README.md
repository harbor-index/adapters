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
  - `environment/Dockerfile` checks out `base_commit`, removes all git history/refs/tags/reflogs/submodule `.git` links, strips leaked `PR1_*`/`PR2_*`/`FORESIGHT_*` environment variables, deletes `/opt/install` recipes and `/usr/local/bin/run_state*` helpers, and initializes a single clean orphan commit.
  - `[[verifier.collect]]` creates a fast delta `submission_bundle.tar.gz` against `/etc/foresight_base_manifest.json` (falling back to a full `/testbed` pack if the manifest is missing or altered).
  - `tests/Dockerfile` starts from the pristine prebuilt upstream image, refreshes the exact pinned `5c0f148` runner scripts (`run_state*.sh`, `*_to_junit.py`, `*_run_tests.sh`), and executes `tests/grade.py` without exposing any future commits or test files to the agent container.
- **Verbatim Upstream Runner & Scoring Fidelity**:
  - Reproduces upstream `minisweagent/evaluation/foresight.py` (`parse_junit`, `_lookup`, `_score`, `_run_overlay`, `evaluate_foresight`) across all 4 runners (`pytest`, `django`, `node`, `go`), including per-instance upstream overrides (`FORESIGHT_REUSE_ENV=0` for `axios__10833-11029` and `NPY_DISABLE_CPU_FEATURES` for `pandas__44267-46798`).
  - Records primary `reward = frr` in `/logs/verifier/reward.txt` and detailed sub-metrics (`frr`, `pr1_resolved`, `pr1_f2p_resolved`, `no_regressions`, `anticipation_resolved`, `pr1_f2p_pct`, `p2p_pct`, `anticipation_f2p_pct`) in `/logs/verifier/reward.json`.
- **Defense-in-Depth Anti-Cheat Verification**:
  - Blocks/reverts unauthorized test-harness hijack surfaces (`conftest.py`, `sitecustomize.py`, `usercustomize.py`, `*.pth`, `pytest.ini`, `tests/runtests.py`, `tests/test_sqlite.py`, `*_test.go`, new JS/TS runner configs, escaping symlinks) — verified 0/212 collisions with Foresight-SWE gold patches.
  - Executes a live **Runtime Canary Integrity Probe** (Python 3.7+ compatible across `pytest`, `django`, and `node` containers) plus 0/212-collision diff tamper-hook scanning whenever tests report 100% pass, defeating in-source test-framework monkey-patching (e.g., overriding `TestReport.from_item_and_call` or `unittest.TestResult`).
- **Deterministic Task Generation & Frozen Parity Split**:
  - Deterministic registry-safe task IDs (`<repo>-<pr1>-<pr2>`) with `--split full|parity`, `--limit`, `--task-ids`, `--overwrite`, and `--dataset-path`.

## Generated Task Structure

```text
<output-dir>/
└── <task-name>/                  # e.g. aiohttp-11018-11296
    ├── task.toml                 # Harbor task config (environment_mode = "separate", cpus = 4)
    ├── instruction.md            # Exact unmodified PR1 problem_statement
    ├── environment/
    │   └── Dockerfile            # Scrubbed agent container at base_commit (zero future history/leaks)
    ├── solution/
    │   ├── solve.sh              # Applies pr1.patch + pr2.patch via apply_oracle.py
    │   ├── apply_oracle.py       # Strict PR1 + progressive-context PR2 oracle applier (Py3.7+)
    │   ├── pr1.patch             # PR1 gold patch
    │   └── pr2.patch             # PR2 anticipation_patch
    └── tests/
        ├── Dockerfile            # Pristine separate verifier image with pinned 5c0f148 helpers
        ├── test.sh               # Separate verifier entry script -> /logs/verifier/reward.{txt,json}
        ├── grade.py              # Verbatim upstream JUnit grader + anti-cheat & runtime canary (Py3.7+)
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

### Model-vs-Model Parity (Frozen 24-Task Stratified Subset)

Model-vs-model parity on the frozen 24-task stratified subset (`--split parity`, seed `20261101`, 18 repos, all 4 runners/languages) is frozen and queued pending API key provisioning. No model scores are fabricated; metrics below will be populated after running 3 symmetric trials per side against the frozen verifier.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| mini-swe-agent@5c0f148 | deepseek-v4-flash (pending) | foresight_resolve_rate (FRR) | 3 | 24 (11.32%) | TBD (pending) | TBD (pending) |

### Evaluator Replay Parity & Three-State Verification (Frozen Verifier v2)

Before model-vs-model runs, the frozen verifier (`v2`, SHA-256 `6ee8e44ec5f42adc12928f982217c927d72f49df219ef3008c133db10e2a6d15`) passed full deterministic verification:

- **Evaluator Replay Parity**: **20/20 (100.0% bit-exact match)** across all 4 runners (`attrs__1401-1417` [pytest], `django__12090-37117` [django], `astro__14169-54793` [node], `caddy__6232-6429` [go]) × 5 patch classes (`empty`, `pr1_only`, `full_oracle`, `broken_pr1`, `broken_ant`) fed identically into unmodified upstream `evaluation/foresight.py` vs. Harbor `tests/grade.py`.
- **Three-State Harbor CLI Verification (31 unique instances / 93 trials — 100% of dev16 + 100% of frozen parity24)**:
  - **No-op (`-a nop`)**: **0/31 false positives** (`0.0%` FP; all 31/31 score `FRR = 0.0` and `pr1_resolved = 0.0`).
  - **PR1-Only Gold (matching upstream `--gold` sanity check)**: **31/31 (100.0%)** pass 100% of PR1 `FAIL_TO_PASS` and **31/31 (100.0%)** score `anticipation_resolved = 0.0` (`29/31` score `pr1_resolved = 1.0`; the 2 non-100% P2P tasks are documented upstream test behaviors below).
  - **Full Oracle (`patch` + `anticipation_patch`)**: **19/31 (61.3%)** score `FRR = 1.0` (**6/6 Django**, **8/12 Pytest**, **3/9 Node**, **2/4 Go**), and **23/31 (74.2%)** pass 100% of `ANTICIPATION_FAIL_TO_PASS`; every non-FRR case is explained by verified upstream cross-PR drift or P2P behavior (see `Notes & Caveats`).
- **Anti-Cheat & Leakage Audit**: **4/4** live agent containers verified zero leakage; live reward-forgery/env-hijack/manifest-deletion attack blocked (`reward = 0.0`); **0/4** false positives on adversarial negative-control payloads across all 4 runners (including catching runtime `TestReport.from_item_and_call` monkey-patching inside source files).

### Parity Reproduction Commands

```bash
# 1. Original upstream Foresight-SWE side (pinned commit 5c0f148)
UPSTREAM_DIR=/path/to/Foresight-SWE \
DATASET=/path/to/verified.jsonl \
MODEL=deepseek/deepseek-v4-flash \
RUNS=3 WORKERS=4 \
bash src/foresight-swe/scripts/run_original_parity.sh

# 2. Harbor side (symmetric 24-task frozen parity subset)
AGENT=mini-swe-agent \
MODEL=deepseek/deepseek-v4-flash \
RUNS=3 CONCURRENCY=4 \
bash src/foresight-swe/scripts/run_harbor_parity.sh
```

## Notes & Caveats

- **Prebuilt image leakage remediation**: Upstream `docker.io/shaswatpatel123/foresight-swe:inst-*-pr1` images include full `.git` history (containing `pr1_head_sha`, `pr2_base_sha`, `pr2_head_sha`, branches, tags, and `reflog`), commit-indexed `/opt/install/*.json` recipes, grading scripts in `/usr/local/bin/`, and `PR1_*`/`PR2_*`/`FORESIGHT_*` environment variables. Because Harbor runs agents directly inside `environment/Dockerfile`, this adapter strips all of those artifacts in `environment/Dockerfile` and runs grading inside a separate verifier container (`environment_mode = "separate"`, `tests/Dockerfile`).
- **In-image helper refresh**: Prebuilt upstream images ship older copies of `/usr/local/bin/run_state*.sh`. Mirroring upstream `evaluation/foresight.py::_refresh_helpers()`, `tests/Dockerfile` refreshes the exact runner scripts from pinned commit `5c0f148228e132fb6fb2ee12e57956386ff027c1`.
- **Why Full Oracle (`pr1.patch` + `pr2.patch`) does not achieve 100% `FRR` on all instances**: Upstream Foresight-SWE itself only ships a PR1-only `--gold` sanity check, because in 210/212 instances `pr2_base_sha != pr1_head_sha`. Across our 31 verified instances (93 trials), PR1-only achieves **31/31 (100%) `pr1_f2p=100%` and 31/31 (100%) `anticipation=0%`**, while mechanically stacking `pr2.patch` onto `base_commit + pr1.patch` encounters three inherent upstream dataset phenomena:
  1. **Intervening refactoring code drift (7/31)**: `pandas__44267-46798`, `hono__1428-39410`, `numpy__12065-21860`, `pillow__6444-6817`, `svelte__12810-15446`, `svelte__13568-14229`, and `axios__10833-11029` have thousands of intervening commits between PR1 and PR2 that refactored the same functions, so mechanical patch stacking conflicts or mis-applies (the task remains solvable by an agent editing `base_commit`). Non-code release-notes/docs files added between PR1 and PR2 (present in 26/212 instances, e.g., `docs/releases/4.2.2.txt`) are skipped cleanly with a log message in `apply_oracle.py`.
  2. **PR2 behavior/API shift relative to PR1 tests (3/31)**: On `gitea__38039-38170` (both patches apply strictly), PR2 (`#38170`) split `isPrivateIP` into `isReservedIP`, reversing PR1's `TestReservedRanges` assertion on `100.64.0.1` (`ant=100%, p2p=100%, pr1=0%`). On `svelte__17258-17819`, PR2 shifts 1 of ~1,100 P2P tests (`pr1=100%, ant=100%, p2p=99.91%`). On `httpx__2252-2671`, both patches apply strictly but the PR2 test depends on an intervening API change.
  3. **Upstream P2P test behaviors (2/31 — preserved verbatim for parity)**:
     - `axios__5306-5353`: Upstream `test/unit/adapters/http.js:1358` (`should support HTTPS protocol`) issues a live request to `https://www.google.com`, which times out in offline containers (`64/65` P2P = `98.46%` even on `nop`, `pr1_only`, and `full_oracle`, while `pr1_f2p=100%` and `ant=100%`).
     - `caddy__6232-6429`: Upstream `run_state_go.sh` at `pr1_head_sha` deterministically fails 2/59 P2P tests (`TestHTTPRedirectWrapperWithLargeUpload`, `TestRespondWithJSON`; `p2p=96.61%`), independently reproduced bit-for-bit on unmodified upstream (`5/5` bit-exact match in Gate 3 Replay Parity).
- **Python 3.7 compatibility inside legacy Node images**: Some upstream Node containers (e.g., `axios__5306-5353`, `axios__10833-11029`) ship system Python 3.7.3. Both `tests/grade.py` and `solution/apply_oracle.py` are strictly Python 3.7-compatible and verified inside the Python 3.7.3 container.
- **Offline cache defaults & CPU sizing**: `tests/grade.py` sets `setdefault(...)` for `UV_OFFLINE=1`, `npm_config_offline=true`, `pnpm_config_offline=true`, and `COREPACK_ENABLE_NETWORK=0` (all overridable via `[verifier.env]`) so offline containers use baked dependency caches instead of stalling on registry lookups. `task.toml` allocates `cpus = 4` to avoid Go TLS PKI timeout flakes under low-CPU contention.
- **Anti-cheat harness guards**: `tests/grade.py` combines path-based harness protection (0/212 gold collisions), diff-level tamper-hook scanning (0/212 gold collisions), and a live Runtime Canary Integrity Probe (`pytest` / `django` / `node`).
- **Per-instance upstream overrides**: Preserves upstream `_NO_REUSE_INSTANCES` (`axios__10833-11029` sets `FORESIGHT_REUSE_ENV=0`) and `_NO_AVX512_INSTANCES` (`pandas__44267-46798` sets `NPY_DISABLE_CPU_FEATURES`).
- **Disk footprint**: Each instance references its own prebuilt Docker image (`~0.4–2.5 GB` compressed). Running large batches locally requires periodic image pruning (`docker rmi`) if Docker root storage is limited.

## Installation / Prerequisites

- Python `>= 3.11` and [`uv`](https://docs.astral.sh/uv/)
- Harbor CLI (`>= 0.28.0` with `environment_mode = "separate"` support): `uv tool install harbor`
- Docker Engine (`linux/amd64` container support) with network access to `docker.io/shaswatpatel123/foresight-swe` (or pre-loaded image tarballs)

## Troubleshooting

- **Docker Hub rate limits or proxy environments**: Pre-pull images via `crane pull --platform linux/amd64 docker.io/shaswatpatel123/foresight-swe:inst-<id>-pr1 <tar>` and load via `docker load -i <tar>`.
- **Disk exhaustion during large runs**: Set `environment.delete: true` in `run_foresight_swe.yaml` and prune unused `shaswatpatel123/foresight-swe` and generated task images between batches.
- **Node/TS monorepo rebuild timeouts**: Some TypeScript monorepo tasks (`astro`, `svelte`, `vite`) rebuild workspace packages during verification (`_recipe_needs_install`). Increase `[verifier].timeout_sec` or pass `--timeout-multiplier 2.0` if running on constrained CPUs.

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

- **Adapter contributor**: `kaikai23` (`TODO_REAL_NAME`, `TODO_ACADEMIC_EMAIL@institution.edu`)
- **Original benchmark authors**: Shaswat Patel, Michel Liao, Peter Henderson, He He, Valerie Chen (NYU / Princeton, MIT License)
