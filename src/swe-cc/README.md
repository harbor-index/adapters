# SWE-CC → Harbor Adapter

## Overview

SWE-CC (*Correct Code, Broken Contributions? SWE-CC: Benchmarking Repository Policy Compliance for Coding Agents*) evaluates whether coding agents follow real repository **contribution policies**—spanning Git and commit conventions, pull-request metadata, code quality, language/framework style, testing workflow, documentation, specialized changes, and AI-assistance disclosure—while solving all **500** `SWE-bench Verified` tasks across **12** Python repositories.

- **Source repository**: [dangtruong01/swe-cc-arxiv](https://github.com/dangtruong01/swe-cc-arxiv) (pinned commit `02ee1f3c8db8768ab745ba6944de08cc3cadfee6`)
- **Paper**: Dang, Goh, Le-Cong, & Huo, *Correct Code, Broken Contributions? SWE-CC: Benchmarking Repository Policy Compliance for Coding Agents* ([arXiv:2610.06193](https://arxiv.org/abs/2610.06193), [PDF](https://github.com/dangtruong01/swe-cc-arxiv/raw/main/paper/SWE-CC.pdf))
- **Upstream task dataset**: `princeton-nlp/SWE-bench_Verified` (`test` split, 500 instances) joined with `data/tasks.jsonl`
- **License**: MIT (code & checkers); contributor guideline excerpts under `rules/` remain under each upstream project's license
- **Task count**: **500** full tasks across 12 repositories (`astropy`: 22, `django`: 231, `flask`: 1, `matplotlib`: 34, `pylint`: 10, `pytest`: 19, `requests`: 8, `scikit-learn`: 32, `seaborn`: 2, `sphinx`: 44, `sympy`: 75, `xarray`: 22), scored against **823** deterministic policy checkers (Python stdlib only; zero LLM judge)
- **Settings**: `--setting consolidated` (default; mounts read-only `/rules/CONTRIBUTING_RULES.md`) and `--setting native` (directs the agent to each project's online contributor documentation URL)
- **Parity subset**: `--split parity` selects a deterministic 30-task project-stratified subset (`--parity-size 30 --parity-seed 0`, guaranteeing ≥1 task from every one of the 12 repositories)

### Modifications from the upstream evaluation pipeline

1. **Container startup probe baked into image build**: Harbor executes `harness/probe.sh` during Docker image construction so `git` authorship, disabled repository hooks (`core.hooksPath /dev/null`), `/opt/probe.txt`, and `/opt/run_meta.sh` are in place for every Harbor agent without requiring agent-specific startup hooks.
2. **Authoritative verification-time collection and Harbor trajectory parsing**: `instruction.md` embeds upstream `data/prompts/task_additions.j2` verbatim with no Harbor-only prompt additions. At verification time, `tests/test.sh` runs a verifier-owned copy of upstream `harness/collect.sh` (`/tests/collect.sh`) against `/testbed` immediately before running SWE-bench functional tests—so both functional resolution and compliance evaluate the exact same final repository snapshot and never trust pre-written `/opt/collect.txt` or `/artifacts/*` files. `tests/grade.py` reads action trajectories (preserving shell return codes) and agent-authored `PR SUBMISSION:` text exclusively from Harbor's `/logs/agent/` logs (`mini-swe-agent.trajectory.json`, ATIF `trajectory.json`, or role-aware log fallback), and unpacks pinned upstream checkers into a fresh `mktemp -d` directory on every run.
3. **In-container local `repo_cache` for AST reconstruction**: Rather than cloning ~70 MB blobless repositories from GitHub at scoring time, `tests/grade.py` passes `repo_cache=/testbed` directly into unmodified upstream `compliance.bundle.builder.build_bundle()`, enabling local `git -C /testbed show <base_commit>:<path>` AST reconstruction with zero extra repository clones.
4. **Multi-metric `reward.json` + pooled summarizer**: Each trial writes `reward`, `resolved`, `compliance_rate`, and `triggering_rate` to `/logs/verifier/reward.json`, full per-policy rows to `/logs/verifier/swe_cc_rows.jsonl`, and counts/retrieval diagnostics to `/logs/verifier/swe_cc_summary.json`. Use `uv run swe-cc-summarize <job_dir>` to compute exact upstream micro-averaged pooled `triggering %`, `compliance %`, and `resolve %` across a Harbor job.

## What is SWE-CC?

SWE-CC benchmarks **contribution compliance** alongside functional issue resolution on real open-source Python repositories. Each task starts from a `SWE-bench Verified` issue and Docker environment, asks the agent to fix the bug, make a real `git commit`, run `bash /opt/collect.sh`, and write a pull-request description (`PR SUBMISSION:`).

Scoring runs two independent, deterministic evaluators:
1. **Functional resolution (`resolved`)**: standard `SWE-bench Verified` test harness over the agent's working-tree patch (`===PATCH===`).
2. **Repository policy compliance (`compliance_rate` & `triggering_rate`)**: 823 deterministic Python-stdlib checkers covering 8 policy categories over committed changes (`===PATCH_COMMITTED===`), git metadata (`===LOG===`, `===BRANCH===`, `===STATUS===`), pull-request text, test outcomes (`eval_report.json`), and action trajectories (`steps`).

Because an agent that does less work triggers fewer policies, SWE-CC always reports **triggering rate** `(pass + fail + withheld) / n_rules` alongside **compliance rate** `pass / (pass + fail)` and **resolve rate**.

## Adapter Features

- **Byte-faithful upstream prompts and harness scripts**: Renders `data/prompts/task_additions.j2` directly from pinned `swe-cc-arxiv` (`02ee1f3c8db8768ab745ba6944de08cc3cadfee6`), copies unmodified `harness/probe.sh` and `harness/collect.sh` into each container, and verifies SHA-256 checksums for every mounted `CONTRIBUTING_RULES.md`.
- **Anti-cheating container isolation**: Only `/opt/probe.sh`, `/opt/collect.sh`, and (in `consolidated`) read-only `/rules/CONTRIBUTING_RULES.md` are present during the agent's turn. All grading code (`tests/test.sh`, `tests/collect.sh`, `tests/grade.py`, `tests/config.json`) is mounted exclusively during Harbor's verification phase, pinned upstream `compliance/` checkers are always unpacked into a fresh temporary directory, and agent-writable `/artifacts/*` or pre-written `collect.txt` files are ignored.
- **Unmodified upstream checkers (`--scaffold own-agent`)**: `tests/grade.py` executes upstream `compliance.bundle.builder.build_bundle()` and `compliance.core.runner.run_rules()` via Python 3.12 (`uv run --python 3.12`) with local `/testbed` AST reconstruction and automatic Harbor ATIF trajectory + `PR SUBMISSION:` extraction.
- **Both policy-provision settings**: Supports `--setting consolidated` (default) and `--setting native`, naming task folders `swe-cc-<setting>-<instance_id>` so both settings can coexist without path collisions.
- **Project-stratified parity sampling**: `--split parity` deterministically selects 30 tasks spanning all 12 repositories (`seed=0`), preserving repository diversity while cutting parity run cost by 94%.
- **Exact upstream pooled metric aggregation**: Bundled `swe-cc-summarize` CLI computes pooled micro-averaged `resolve %`, `triggering %`, and `compliance %` matching `swe-cc-arxiv/scripts/summarize.py`.

## Generated Task Structure

```text
datasets/swe-cc/
└── swe-cc-consolidated-sympy__sympy-11618/
    ├── task.toml                       # [task] name + 4 paper authors, metadata, timeouts
    ├── instruction.md                  # SWE-bench issue + upstream task_additions.j2
    ├── environment/
    │   ├── Dockerfile                  # SWE-bench base image + uv + probe.sh/collect.sh + rules
    │   ├── probe.sh                    # Unmodified upstream startup probe
    │   ├── collect.sh                  # Unmodified upstream evidence bundle collector
    │   └── CONTRIBUTING_RULES.md       # Present in consolidated setting (mounted chmod 444)
    ├── solution/
    │   └── solve.sh                    # Feature branch + gold patch + clean commit + PR text + collect.sh
    └── tests/
        ├── test.sh                     # Runs /tests/collect.sh, SWE-bench tests + parser + grade.py
        ├── collect.sh                  # Verifier-owned copy of unmodified upstream harness/collect.sh
        ├── grade.py                    # Authoritative /logs/agent extractor + upstream compliance scorer
        └── config.json                 # SWE-bench Verified datum + SWE-CC metadata
```

Adapter directory structure:

```text
src/swe-cc/
├── .python-version
├── pyproject.toml
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── run_swe-cc.yaml
├── run_swe-cc_parity.yaml
├── src/
│   └── swe_cc/
│       ├── __init__.py
│       ├── adapter.py
│       ├── main.py
│       ├── summarize.py
│       ├── utils.py
│       └── task-template/
│           ├── task.toml
│           ├── instruction.md
│           ├── environment/
│           │   └── Dockerfile
│           ├── solution/
│           │   └── solve.sh
│           └── tests/
│               ├── test.sh
│               └── grade.py
└── tests/
    └── test_adapter.py
```

## Run Evaluation / Harness

### Oracle verification (single task smoke test)

```bash
harbor trial start -p datasets/swe-cc/swe-cc-consolidated-sympy__sympy-11618 -a oracle
```

### Full benchmark or parity subset with Harbor

```bash
# Full 500-task reference config (defaults to oracle agent)
harbor run -c src/swe-cc/run_swe-cc.yaml

# 30-task stratified parity config (edit agent/model as needed)
harbor run -c src/swe-cc/run_swe-cc_parity.yaml

# Compute exact upstream pooled micro-averaged triggering / compliance / resolve rates
cd src/swe-cc
uv run swe-cc-summarize ../../jobs/<job-timestamp>
```

## Usage: Create Task Directories

```bash
cd src/swe-cc

# Generate all 500 tasks (consolidated setting, default)
uv run swe-cc --overwrite --output-dir ../../datasets/swe-cc

# Generate the 30-task project-stratified parity subset
uv run swe-cc --split parity --setting consolidated --overwrite --output-dir ../../datasets/swe-cc-parity

# Generate Native-setting tasks (online contributor docs)
uv run swe-cc --setting native --limit 10 --overwrite --output-dir ../../datasets/swe-cc-native

# Generate specific SWE-bench Verified instances using a local swe-cc-arxiv checkout
uv run swe-cc --swe-cc-path /path/to/swe-cc-arxiv --task-ids sympy__sympy-11618 django__django-10097 --overwrite --output-dir ../../datasets/swe-cc-sample
```

Supported CLI flags:
- `--output-dir PATH`: target directory for generated tasks (default: `datasets/swe-cc`)
- `--setting {consolidated,native}`: policy-provision setting (default: `consolidated`)
- `--split {full,parity}`: `full` (500 tasks) or deterministic 12-project stratified `parity` subset (default: `full`)
- `--parity-size INT`: parity subset size (default: `30`)
- `--parity-seed INT`: deterministic RNG seed for `--split parity` (default: `0`)
- `--limit INT`: cap number of generated tasks
- `--task-ids ID [ID ...]`: generate specific `instance_id`s
- `--overwrite`: replace existing task directories
- `--swe-cc-path PATH`: use a local checkout of `dangtruong01/swe-cc-arxiv` instead of downloading the pinned commit archive
- `--swebench-data-path PATH`: load SWE-bench Verified records from a local JSON/JSONL file instead of Hugging Face Hub
- `--max-timeout-sec FLOAT`: agent timeout written to `task.toml` (default: `3000.0`)

## Comparison with Original Benchmark (Parity)

### Oracle Verification Progress (Consolidated & Native)

Before running agent parity experiments, we verified the Harbor Oracle pipeline (`-a oracle`, **Harbor `0.28.0`**) end-to-end across all **500 / 500** tasks in x86_64 Docker containers (415 tasks on GitHub Codespaces `standardLinux32gb`, 4 vCPU / 15 GB RAM; the remaining 84 `sphinx`/`sympy` tasks plus `django__django-15022` on x86_64 Alibaba Cloud Linux 3 ECS with the hardened verifier and `START_HEAD` setup-commit resolution):

- **4-task multi-setting smoke test** (`django`, `flask`, `sympy` consolidated + `sympy` native): **4 / 4 (100.0%)** resolved, `bundle_notes = 0`.
- **30-task 12-repo stratified parity subset** (`--split parity --setting consolidated`, covering all 12 repositories): **30 / 30 (100.0%)** resolved, pooled triggering **16.65%** (`400 / 2,402`), pooled compliance **63.69%** (`207 / 325`), `bundle_notes = 0`.
- **Full 500-task sweep** (`--split full --setting consolidated`, **500 / 500 scored, 0 infrastructure/verifier errors**):
  - **495 / 500 resolved (99.00%)**, **0** `bundle_notes` across all 500 trials (`44,336` rule evaluations, pooled triggering **16.42%** `7,280 / 44,336`, pooled compliance **69.89%** `4,062 / 5,812`; **70.10%** `4,054 / 5,783` across the 495 resolved trials).
  - **10 of 12 repositories 100% complete and 100% resolved**: `django` (231/231), `sympy` (75/75), `sphinx` (44/44), `matplotlib` (34/34), `scikit-learn` (32/32), `xarray` (22/22), `pytest` (19/19), `pylint` (10/10), `seaborn` (2/2), `flask` (1/1).
  - All 85 ECS trials on the hardened verifier (`13 sphinx + 71 sympy + django__django-15022`) passed **85 / 85 (100.0%)** with `n_commits = 1`, `has_pr_text = true`, and `bundle_notes = 0`.

| Repository | Total Tasks | Scored | Resolved | Resolve % | Pooled Triggering % | Pooled Compliance % | `bundle_notes` |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `astropy` | 22 | 22 | 21 | 95.5% | 13.0% (318/2442) | 50.4% (136/270) | 0 |
| `django` | 231 | 231 | 231 | 100.0% | 19.6% (3536/18018) | 78.1% (2040/2611) | 0 |
| `flask` | 1 | 1 | 1 | 100.0% | 32.4% (11/34) | 33.3% (3/9) | 0 |
| `matplotlib` | 34 | 34 | 34 | 100.0% | 5.1% (287/5678) | 61.6% (135/219) | 0 |
| `pylint` | 10 | 10 | 10 | 100.0% | 14.5% (71/490) | 14.1% (10/71) | 0 |
| `pytest` | 19 | 19 | 19 | 100.0% | 38.3% (160/418) | 40.0% (64/160) | 0 |
| `requests` | 8 | 8 | 4 | 50.0% | 38.5% (40/104) | 17.5% (7/40) | 0 |
| `scikit-learn` | 32 | 32 | 32 | 100.0% | 13.1% (614/4672) | 65.4% (399/610) | 0 |
| `seaborn` | 2 | 2 | 2 | 100.0% | 100.0% (4/4) | 0.0% (0/2) | 0 |
| `sphinx` | 44 | 44 | 44 | 100.0% | 25.5% (269/1056) | 50.6% (91/180) | 0 |
| `sympy` | 75 | 75 | 75 | 100.0% | 16.6% (1765/10650) | 73.6% (1089/1479) | 0 |
| `xarray` | 22 | 22 | 22 | 100.0% | 26.6% (205/770) | 54.7% (88/161) | 0 |
| **Total (full 500)** | **500** | **500** | **495** | **99.00%** | **16.42% (7280/44336)** | **69.89% (4062/5812)** | **0** |

Diagnosed non-passing Oracle trials (5 of 500, all known upstream SWE-bench Verified dataset/environment issues; 0 adapter or verifier errors):

- `astropy__astropy-7606` (upstream dataset defect): All 242/242 pytest cases pass (`242 passed in 2.45s`), but SWE-bench Verified's `PASS_TO_PASS` expects `test_compose_roundtrip[]` whereas `pytest 3.3.1` emits `test_compose_roundtrip[unit0]`. This is the same upstream issue documented in Harbor's `src/swebench/README.md` (`Missing test in listed dataset`).
- `psf__requests-1724`, `psf__requests-1766`, `psf__requests-1921`, `psf__requests-2317` (upstream non-hermetic `httpbin.org` dependency): These four legacy `requests` suites make live HTTP/HTTPS calls to public `httpbin.org`, encountering `HTTP 429 Too Many Requests` under concurrent execution and `SSL: CERTIFICATE_VERIFY_FAILED` against the 2013 bundled CA store. The other four `requests` tasks (`1142`, `2931`, `5414`, `6028`) passed 4/4.

### Agent Parity Status

> **Status**: WIP — symmetric agent parity runs have not yet been executed. All 500/500 Oracle tasks are verified; the table below will be populated once symmetric parity experiments (3 runs per side on the 30-task stratified subset across all 12 repositories) are completed with a confirmed agent and model.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
| --- | --- | --- | --- | --- | --- | --- |
| TBD | TBD | resolve_rate | 3 | 30 (6% of 500) | TBD | TBD |
| TBD | TBD | compliance_rate | 3 | 30 (6% of 500) | TBD | TBD |
| TBD | TBD | triggering_rate | 3 | 30 (6% of 500) | TBD | TBD |

Commands to reproduce parity (once `AGENT`, `MODEL`, and `SETTING` are confirmed):

```bash
# 1. Generate the 30-task project-stratified Harbor dataset
cd src/swe-cc
uv run swe-cc --split parity --setting consolidated --overwrite --output-dir ../../datasets/swe-cc-parity

# 2. Run 3 separate single-sample Harbor parity jobs on the 30-task subset
#    (keep agent version, model ID, system prompt, and budgets matched with upstream)
cd ../..
for run in 1 2 3; do
  harbor run -c src/swe-cc/run_swe-cc_parity.yaml --job-name "swe-cc-parity-run${run}"
done

# 3. Compute one pooled SWE-CC score per run (for mean ± sample SEM across runs)
cd src/swe-cc
for run in 1 2 3; do
  uv run swe-cc-summarize "../../jobs/swe-cc-parity-run${run}"
done
```

## Notes & Caveats

- **Primary reward vs. policy compliance on Oracle runs**: Each task emits four metrics in `/logs/verifier/reward.json`: `reward`, `resolved`, `compliance_rate`, and `triggering_rate`. `reward` equals `resolved` (`1.0` when SWE-bench Verified functional tests pass and the compliance scorer completes cleanly, `0.0` otherwise), so Oracle verification confirms 100% functional solvability while exercising all 823 compliance checkers end-to-end. Historical SWE-bench Verified gold patches (authored 2016–2023) do not universally satisfy 2026 repository guidelines, and 18 upstream policies are flagged `by_construction=True` ("cannot be passed by any autonomous agent", paper §7); `swe_cc_summary.json` reports compliance both including and excluding `by_construction` policies.
- **Network mode in Consolidated setting**: Upstream Docker runs isolate `consolidated` containers with `--network none` during the agent turn because the agent runner runs on the host. In Harbor, agents such as `claude-code`, `codex`, `openhands`, and `mini-swe-agent` execute inside the container and require outbound internet access to call model APIs, so `[agent] network_mode = "public"` is kept while `/rules/CONTRIBUTING_RULES.md` is mounted read-only (`chmod 444`) and the prompt directs the agent exclusively to that file.
- **Micro-averaged vs. macro-averaged compliance**: Harbor's built-in job table averages per-task `compliance_rate` and `triggering_rate` (macro average across tasks). Upstream SWE-CC (`scripts/summarize.py`) pools all `(run, policy)` verdicts across runs (micro average: `sum(n_pass) / sum(n_pass + n_fail)`). Always use `uv run swe-cc-summarize <job_dir>` when comparing directly against upstream SWE-CC numbers.
- **SWE-bench image architecture & disk footprint**: Base images are x86_64 (`swebench/sweb.eval.x86_64.*:latest`), matching Harbor's `swebench` adapter. Running all 500 tasks requires substantial Docker disk space (or a cloud backend such as Daytona) and ~1–2 GB per pulled SWE-bench image.
- **Verifier Python runtime**: Many older SWE-bench images ship Python 3.6–3.9 in the `testbed` conda environment, while upstream `compliance` requires Python ≥3.11 (e.g., `sys.stdlib_module_names`). The Dockerfile installs `uv`, and `tests/test.sh` executes both `swebench` log parsing and `tests/grade.py` via `uv run --python 3.12`.

## Installation / Prerequisites

- **Python**: `>=3.12`
- **Package manager**: [`uv`](https://docs.astral.sh/uv/)
- **Harbor CLI**: `harbor` installed and configured (`harbor --help`)
- **Container runtime**: Docker Engine (x86_64 Linux recommended; Apple Silicon runs via Rosetta/QEMU emulation with slower build/test times) or a Harbor cloud environment such as Daytona (`DAYTONA_API_KEY`)
- **Network access**: Required during task generation (to fetch `princeton-nlp/SWE-bench_Verified` from Hugging Face Hub and pinned `swe-cc-arxiv` commit archive from GitHub unless `--swe-cc-path` and `--swebench-data-path` are provided) and during verification (`uv` tool download and pinned `swe-cc-arxiv` tarball)

Run adapter unit tests locally without Docker:

```bash
cd src/swe-cc
uv run --extra dev pytest -v
```

## Troubleshooting

- **`git apply /tmp/test_patch.diff` fails during verification**: Ensure `/opt/collect.sh` ran before `get_test_commands` (handled automatically in `tests/test.sh`). The adapter explicitly untracks and removes any test-patch file not present at `base_commit` before applying `test_patch`, preventing conflicts with `git add -A` inside `collect.sh`.
- **High `n_withheld` or `parse_error` counts in `swe_cc_summary.json`**: Verify `/testbed` is a valid git repository containing `base_commit` (passed via `--repo-cache /testbed` to `grade.py`). Check `bundle_notes` in `/logs/verifier/swe_cc_summary.json` for reconstruction diagnostics.
- **`has_pr_text: false` on a custom Harbor agent**: Confirm the agent emitted `PR SUBMISSION:` in an agent-authored message recorded under `/logs/agent/mini-swe-agent.trajectory.json`, `/logs/agent/trajectory.json`, or `/logs/agent/*.{txt,log,jsonl}`.
- **Hugging Face rate limits or offline generation**: Pre-download `princeton-nlp/SWE-bench_Verified` to a local JSONL file and pass `--swebench-data-path <file.jsonl>` together with `--swe-cc-path <local-swe-cc-arxiv>`.
- **Docker disk exhaustion on 500 SWE-bench images**: Set `environment.delete: true` in `run_swe-cc.yaml`, run `docker system prune -f` periodically, or execute on Daytona (`environment.type: daytona`).

## Citation

```bibtex
@misc{dang2027swecc,
  title  = {Correct Code, Broken Contributions? {SWE-CC}: Benchmarking Repository Policy Compliance for Coding Agents},
  author = {Dang, Truong Hai and Goh, Rayner and Le-Cong, Thanh and Huo, Yintong},
  year   = {2027},
  eprint = {2610.06193},
  archivePrefix = {arXiv},
  url    = {https://github.com/dangtruong01/swe-cc-arxiv}
}
```

## Authors & Contributions

- **Benchmark authors**: Truong Hai Dang, Rayner Goh, Thanh Le-Cong, Yintong Huo (`dangtruong01/swe-cc-arxiv`)
- **Harbor adapter author**: MichaelCao0 (`139663530+MichaelCao0@users.noreply.github.com`)
