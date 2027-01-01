# realswe

Harbor adapter for [RealSWE](https://arxiv.org/abs/2608.27831) (*RealSWE: A Compositional Evaluation of Coding Agents under Realistic User Requests*). Generates all **381** released tasks (121 SWE-bench Verified + 260 SWE-bench Pro) as Harbor Contract v1 task directories from a pinned commit (`24bdd4a`) of [gyuhyeong-k/RealSWE](https://github.com/gyuhyeong-k/RealSWE) (MIT licensed).

Status: **WIP.** Static generation, 381/381 Docker Hub digest pinning, 381/381 parent gold/test wiring, offline Verified test runners/parsers, official ScaleAI Pro script wiring, and offline unit tests + validator (`0 errors`) are complete. Container oracle runs (via Daytona `harbor run -e daytona`) and parity experiments are pending Daytona/API keys and maintainer plan confirmation.

## Overview

RealSWE re-expresses 381 SWE-bench Verified (121) and SWE-bench Pro (260) tasks in realistic user-request compositions while keeping each instance's underlying repository, base commit, gold patch, and evaluation test suite identical. Because the upstream RealSWE repository ships `RealSWE-bench/tasks.jsonl` without gold patches or test harnesses, this adapter deterministically combines three pinned sources:

1. **Task prompts & inventory:** `gyuhyeong-k/RealSWE` pinned at `24bdd4af6b11a1fa1325c1e30f0fc8e607bac29e` (clean-tree verified).
2. **Parent gold patches & hidden test specs:** `SWE-bench/SWE-bench_Verified@91aa3ed51b70` and `ScaleAI/SWE-bench_Pro@7ab5114912ba` (auto-cached into `~/.cache/harbor-realswe/parents/`, with strict `base_commit` equality and non-empty gold-patch validation).
3. **Container images & test execution:**
   - All 381 base images are digest-pinned (`@sha256:...`) in bundled `src/realswe/digest_pins.json` (`121` `swebench/sweb.eval.x86_64.*` + `260` `jefzda/sweap-images:*`).
   - Verified tasks (10 Python repos) run an offline `tests/test.sh` inside `/testbed` (`conda activate testbed`) and grade with pure-stdlib log parsers (`pytest`, `django`, `sympy`) inside `tests/verify.py`.
   - Pro tasks (11 Go/Python/JS/TS repos) use official pinned `scaleapi/SWE-bench_Pro-os@66f92766bba6` `run_script.sh` + `parser.py` (with `--no-pro-scripts` offline fallback), then grade via `tests/verify.py`.
   - An agent-visible leak scan fails generation loudly if any hidden gold/test patch header appears in `instruction.md`, `task.toml`, or `environment/Dockerfile`.

## What is RealSWE

RealSWE evaluates coding agents on 381 realistic user requests spanning 192 bug fixes and 189 feature requests across 21 repositories (10 Python Verified repos + 11 Go/Python/JS/TS Pro repos). Rather than idealized GitHub issue descriptions, RealSWE varies information composition (`P` = 278, `PA` = 103 in the released `paper-default` benchmark) and linguistic style, reducing frontier agent resolution rates by 6.4 pp on average and shifting model rankings.

## Adapter Features

- **381/381 pinned, deterministic generation:** Upstream `gyuhyeong-k/RealSWE` commit, parent HuggingFace dataset revisions, `SWE-bench_Pro-os` commit, and all 381 Docker Hub image digests are explicitly pinned.
- **Four named splits:** `--split full` (381), `--split verified` (121), `--split pro` (260), and `--split parity` (stratified 19-task subset, 5.0%, covering all 8 `source x issue_type x composition` cells with round-robin repo spread).
- **Offline, crash-propagating verifier:** `tests/verify.py` requires zero external packages at runtime, writes numeric-only `reward.json` + `reward.txt` atomically (deleting both on any partial-write `OSError`), scores genuine test failures `0` (exit `0`), and propagates verifier infrastructure errors as non-zero exit without leaving partial reward files.
- **No hidden test leaks:** Pro Dockerfiles reset to `base_commit` without running `before_repo_set_cmd`'s gold-test checkout (which runs only in `tests/test.sh`); Verified `tests/test.sh` resets only test-patch paths before applying `/tests/test_patch.diff`.
- **Full author attribution:** All 5 RealSWE authors (Gyuhyeong Kim, Hyojung Gwon, Jeonghyeon Kim, Kyuhong Shim, Sunjae Lee) credited in every generated `task.toml` (`version = "1.0"`).

## Generated Task Structure

```text
<instance_id>/
├── task.toml               # version = "1.0", registry name, 5 RealSWE authors, timeouts, no-network
├── instruction.md          # verbatim RealSWE problem_statement + workdir + timeout suffix
├── environment/
│   └── Dockerfile          # digest-pinned FROM + WORKDIR (/testbed or /app) + Pro base_commit reset
├── solution/
│   ├── solve.sh            # oracle: applies gold.patch via git apply / patch --fuzz=5 fallback
│   └── gold.patch          # parent gold patch (hidden from agent image)
└── tests/
    ├── test.sh             # clears stale reward, applies hidden tests, runs suite, calls verify.py
    ├── verify.py           # stdlib verifier + framed-log audit + atomic reward pair cleanup
    ├── spec.json           # hidden FAIL_TO_PASS / PASS_TO_PASS and repo metadata
    ├── test_patch.diff     # hidden parent test patch
    ├── run_script.sh       # (Pro only) official ScaleAI run_script.sh (or offline fallback)
    └── parser.py           # (Pro only) official ScaleAI parser.py (or offline fallback)
```

Task content (`problem_statement`) is preserved verbatim from `RealSWE-bench/tasks.jsonl`.

## Run Evaluation

Generate tasks, then run oracle verification via Daytona (recommended for single-container prebuilt images) or local Docker:

```bash
uv run realswe --output-dir datasets/realswe --split parity
harbor run -c run_realswe.yaml --output-path runs/realswe-oracle
```

`run_realswe.yaml` defaults to the `oracle` agent on `daytona` (switch `environment.type` to `docker` for local Docker execution).

Verification status:
- **Static & unit tests:** offline `pytest` suite (Verified `pytest`/`django`/`sympy` log parsers, Pro `pro-output.json` grading, anti-spoofing framed-log checks, partial-write `ENOSPC` reward cleanup, native Linux `test.sh` crash propagation, 381/381 digest pin coverage, leak scan, `TaskConfig` schema validation) and `scripts/validate_adapter.py src/realswe` pass with **0 errors**.
- **Container oracle & parity:** pending Daytona API key and maintainer parity-plan confirmation.

## Usage: Create Task Directories

```bash
# all 381 tasks (auto-caches RealSWE, parent parquets, and SWE-bench_Pro-os)
uv run realswe --output-dir datasets/realswe

# stratified 19-task parity subset (5.0%)
uv run realswe --output-dir datasets/realswe --split parity

# Verified-only (121 Python tasks) or Pro-only (260 Go/Python/JS/TS tasks)
uv run realswe --output-dir datasets/realswe --split verified
uv run realswe --output-dir datasets/realswe --split pro

# single task smoke generation
uv run realswe --output-dir datasets/realswe --task-ids astropy__astropy-13579 --overwrite

# fully offline generation using pre-downloaded caches
uv run realswe --output-dir datasets/realswe --source-dir /path/to/RealSWE --parents-dir /path/to/parents --no-pro-scripts
```

## Comparison with Original Benchmark

Plan, pending Daytona oracle verification and team confirmation of model, agent, and budget. Proposed subset: **19 tasks** (5.0% of 381 via `--split parity`), stratified across all 8 `source x issue_type x composition` cells with round-robin repository spread, `k = 3` runs per side with matched agent, model, temperature, and timeouts.

| Agent | Model | Metric | Number of runs | Dataset size | Original performance | Harbor performance |
| --- | --- | --- | --- | --- | --- | --- |
| terminus-2 | pending | Resolved rate (%) | 0 | 19 | pending | pending |

Reproduction commands will be populated with raw per-run scores once parity completes.

```bash
# harbor side (after Daytona oracle passes 100%)
uv run realswe --output-dir datasets/realswe --split parity
harbor run -c run_realswe.yaml --output-path runs/realswe-parity
```

## Notes & Caveats

- **Upstream vs parent licenses (`LICENSE_MANIFEST.json`):** `gyuhyeong-k/RealSWE` itself is **MIT licensed** (`Copyright (c) 2026 Gyuhyeong Kim`). Underlying repositories span 21 open-source repos audited in `LICENSE_MANIFEST.json` (7 GPL-3.0, 4 BSD-3-Clause, 3 AGPL-3.0, 3 NOASSERTION, 1 Apache-2.0, 1 GPL-2.0, 1 MIT, and `matplotlib/matplotlib` whose default branch has no top-level SPDX license file — 14 instances). Only the generator code and metadata are committed to this repository; parent patches/images are fetched at generation/runtime from their respective upstream sources.
- **In-container verifier (not `environment_mode = "separate"`):** Following `src/swebench` and `src/swebenchpro`, RealSWE runs verification inside the task container because tests must execute against the agent's modified `/testbed` or `/app` using the repo's preinstalled conda/Go/Node toolchains.
- **Wrapper `environment/Dockerfile` (no `docker_image` shadowing):** `task.toml` intentionally omits `[environment].docker_image` so Harbor builds the lightweight wrapper Dockerfile on top of the `@sha256:` digest-pinned image — ensuring Pro tasks apply `ENTRYPOINT []`, `WORKDIR /app`, `PYTHONPATH`, and `git reset --hard <base_commit>` reliably without leaking gold test files at build time.
- **Runtime network off:** `[environment] network_mode = "no-network"` disables runtime egress while permitting build-time image pulls. If container smoke reveals any Pro task requiring runtime egress, it will be gated per-task with a documented exception.
- **Empty `pass_to_pass` on some Pro tasks:** 147 of 260 SWE-bench Pro rows ship empty `pass_to_pass` lists upstream (113 non-empty); `verify.py` enforces all non-empty `pass_to_pass` entries and treats empty lists vacuously, matching parent SWE-bench Pro semantics.

## Installation / Prerequisites

Requirements: Python 3.11+, [uv](https://docs.astral.sh/uv/), and `git`. Generation needs no Docker; container execution uses Daytona (`DAYTONA_API_KEY`) or Docker.

```bash
cd src/realswe
uv sync
```

## Troubleshooting

- `not at pinned commit`: `--source-dir` is not at `24bdd4af6b11a1fa1325c1e30f0fc8e607bac29e` or has uncommitted changes. Use a clean pinned checkout or omit `--source-dir` to auto-cache.
- `parent parquet missing`: omit `--parents-dir` to auto-download the two pinned HuggingFace parquets into `~/.cache/harbor-realswe/parents/`, or pass `--parents-dir` pointing at pre-downloaded parquets.
- Offline testing without cloning `SWE-bench_Pro-os`: pass `--no-pro-scripts` to emit deterministic stdlib fallback scripts for Pro tasks.
- Jest hangs or OOMs on Pro JS tasks: the adapter automatically patches `npx jest --verbose --silent` to include `--maxWorkers=1 --forceExit` when copying official `run_script.sh`.

## Citation

```bibtex
@misc{kim2026realswe,
  title         = {RealSWE: A Compositional Evaluation of Coding Agents under Realistic User Requests},
  author        = {Gyuhyeong Kim and Hyojung Gwon and Jeonghyeon Kim and Kyuhong Shim and Sunjae Lee},
  year          = {2026},
  eprint        = {2608.27831},
  archivePrefix = {arXiv},
  primaryClass  = {cs.AI},
  url           = {https://arxiv.org/abs/2608.27831}
}
```

## Authors and Contributions

Adapter engineering by Hyunjun Kim (`hyunjun1121@kaist.ac.kr`, GitHub `@hyunjun1121`): pinned upstream/parent dataset integration, 381/381 Docker Hub digest pinning, offline Verified test runner & stdlib parsers, ScaleAI Pro script integration, leak-gate and atomic-reward verifier hardening, and Harbor Contract v1 packaging. The RealSWE benchmark itself is the work of the authors cited above (MIT license).
