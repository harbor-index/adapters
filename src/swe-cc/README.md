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
- **Separate verifier**. Harbor starts a fresh container from the task's SWE-bench image for grading. The export hook in `task.toml` saves the commit, branch, index and working tree as Git objects and identifiers. Harbor transfers this snapshot and `/logs/agent`. The verifier uses its own Git configuration, tools and copy of `collect.sh`.
- **Unmodified upstream checkers (`--scaffold own-agent`)**: `tests/grade.py` executes upstream `compliance.bundle.builder.build_bundle()` and `compliance.core.runner.run_rules()` via Python 3.12 (`uv run --python 3.12`) with local `/testbed` AST reconstruction and automatic Harbor ATIF trajectory + `PR SUBMISSION:` extraction.
- **Both policy-provision settings**: Supports `--setting consolidated` (default) and `--setting native`, naming task folders `swe-cc-<setting>-<instance_id>` so both settings can coexist without path collisions.
- **Project-stratified parity sampling**: `--split parity` deterministically selects 30 tasks spanning all 12 repositories (`seed=0`), preserving repository diversity while reducing the number of tasks per run by 94%.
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
        ├── test.sh                     # Restores the submission, collects evidence and runs scoring
        ├── restore.sh                  # Validates Git objects and restores the checkout and index
        ├── collect.sh                  # Verifier-owned copy of unmodified upstream harness/collect.sh
        ├── grade.py                    # Authoritative /logs/agent extractor + upstream compliance scorer
        └── config.json                 # SWE-bench Verified datum + SWE-CC metadata
```

Adapter directory structure:

```text
src/swe-cc/
├── .python-version
├── pyproject.toml
├── uv.lock
├── parity/                 # prepare.py, regrade.py and compare.py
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
│               ├── restore.sh
│               └── grade.py
└── tests/
    ├── test_adapter.py
    ├── test_separate_verifier.py
    └── test_parity_alignment.py
```

## Run Evaluation / Harness

### Verify the handoff on one task

Use a Harbor version with separate verifier environments and main-service
collection hooks. Regenerate the task before testing.

```bash
task=datasets/swe-cc/swe-cc-consolidated-pallets__flask-5014
harbor trial start -p "$task" -a oracle
harbor trial start -p "$task" -a nop
```

For Flask 5014, expect Oracle to resolve the issue and nop to leave it
unresolved. Inspect `verifier/collect.txt`, `eval_report.json` and `reward.json`
for each trial. A missing or corrupt Git snapshot should produce a verifier
error at the restore stage and no reward. The agent logs serve as evidence
for the submission text and trajectory. Treat their contents as untrusted
input. The functional tests still execute the submitted project code.

On Flask 5014 we ran these checks with Harbor 0.30.0, Docker 26.1.3
on Linux x86_64 and a 1,280 MiB memory override. We used the same
prebuilt task image for both containers, with cached Python dependencies
and a verifier-only copy of the pinned upstream checkout. Docker events
confirmed that the agent container was destroyed before the verifier
container was created in all three trials.

| Trial | Flask tests passed | Reward | Compliance | Triggering |
|---|---:|---:|---:|---:|
| Oracle | 60/60 | 1 | 3/9 | 11/34 |
| nop | 59/60 | 0 | 0 applicable | 0/34 |
| Unchanged checkout with agent-side uv disabled | 59/60 | 0 | 0 applicable | 0/34 |

In the third trial, the agent lost execute permission on its own `uv`.
The verifier's binary retained its original permissions and SHA-256 digest.
Both negative controls failed only `test_empty_name_not_allowed`.
Their collected evidence, functional reports, per-rule results and rewards
were byte-identical. This check covers the agent-side tool change on one task.

### Full benchmark or parity subset with Harbor

```bash
# Full 500-task reference config (defaults to oracle agent)
harbor run -c src/swe-cc/run_swe-cc.yaml

# For this example use parity/prepare.py with --out ../../datasets/swe-cc-aligned from src/swe-cc
harbor run -c src/swe-cc/run_swe-cc_parity.yaml --override-memory-mb 1280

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

The Oracle sweep and three-round model runs used the earlier shared verifier.
The agent table incorporates a targeted regrade of three saved submissions
with the separate verifier. The pinned archive retains the original scores.

### Historical Oracle verification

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

### Agent comparison

[Upstream SWE-CC](https://github.com/dangtruong01/swe-cc-arxiv/tree/02ee1f3c8db8768ab745ba6944de08cc3cadfee6) · [Original reproduction fork](https://github.com/MichaelCao0/swe-cc-arxiv/tree/c594bf1da6aa27ff3916effe353bd30f5ab7d160/harbor_parity) · [Adapter #87](https://github.com/harbor-index/adapters/pull/87) · [Dataset #405](https://github.com/harbor-framework/harbor-datasets/pull/405) · [Parity #402](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/402) · [Pinned results](https://huggingface.co/datasets/MichaelCaoo/swe-cc-parity-experiments/tree/4370ae190e3909a4969c8467c1fd7882d6e41307/adapters/swe-cc) · [Scoring audit](https://huggingface.co/datasets/MichaelCaoo/swe-cc-parity-experiments/blob/4370ae190e3909a4969c8467c1fd7882d6e41307/adapters/swe-cc/audit/REVIEW.md)

Scores are percentages. Each side has three rounds on the same 30 tasks.
Uncertainty is the sample standard deviation across rounds divided by √3.

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|---|---|---|---:|---:|---:|---:|
| mini-swe-agent@2.4.5 | deepseek/deepseek-flash | resolve_rate | 3 | 30 (6%) | 95.5556 ± 1.1111 | 100.0000 ± 0.0000 |
| mini-swe-agent@2.4.5 | deepseek/deepseek-flash | compliance_rate | 3 | 30 (6%) | 69.5052 ± 0.5610 | 69.1915 ± 0.9378 |
| mini-swe-agent@2.4.5 | deepseek/deepseek-flash | triggering_rate | 3 | 30 (6%) | 28.2542 ± 0.0773 | 27.5465 ± 0.3600 |

**Only the Compliance ranges overlap.** Original resolved 29, 29 and 28 of 30
tasks. Corrected Harbor resolved 30 in each round, one task above the best
Original round. The four Original failures were Sphinx 8595 in round 1,
Django 11749 in rounds 2 and 3, and pytest 5840 in round 3.

**Pylint 7277 correction.** Archived Harbor resolved 29/30 in each round
(96.6667 ± 0.0000%). Its only failure each time was a required
`PASS_TO_PASS` test, `test_jobs_score`, skipped on one CPU.
In [targeted Harbor 0.30.0 replays](https://github.com/harbor-index/adapters/pull/87#issuecomment-8127701754),
we restored each saved commit and trajectory with a separate verifier and
1,280 MiB of memory. The one-CPU round 1 control reproduced the archived
report (122/123). With two CPUs all three reports matched the corresponding
Original report (123/123). Only this test changed. All 147 policy verdicts,
including 31 triggers, stayed the same. No agent submissions were regenerated.

Triggering counts were 681, 680 and
675 on Original and 645, 666 and 674 on Harbor, out of 2,402 rules each round.
The nearest endpoints differ by one activation (0.04163 percentage points).
The difference in means is −0.70774 percentage points, Harbor minus Original.
We report this agent/model combination as unmatched. All 180 scored submissions
are included. The range check uses the unrounded scores in [parity_experiment.json](parity_experiment.json).

In the archived audit, both scoring paths read each saved submission with the same test report,
base revision and collection. They agreed on 14,412 policy decisions and
18,606 individual test results. The wrappers share upstream checkers and
SWE-bench 4.1.0 parsers. This comparison can detect integration differences
but cannot detect shared upstream errors. On 17 of the 30 tasks, trigger counts
varied between repeats on at least one side. For Matplotlib 24570, the three
submissions with an API change note triggered 21 rules each. The other three
triggered 13 each. Sampling is a plausible contributor. The timing and CPU
differences prevent a causal attribution.

### Reproduce the comparison

To verify the published counts without Docker or inference, download the
[pinned evidence directory](https://huggingface.co/datasets/MichaelCaoo/swe-cc-parity-experiments/tree/4370ae190e3909a4969c8467c1fd7882d6e41307/adapters/swe-cc), then run `python3 -B verify.py` from
that directory. The [offline audit](https://huggingface.co/datasets/MichaelCaoo/swe-cc-parity-experiments/tree/4370ae190e3909a4969c8467c1fd7882d6e41307/adapters/swe-cc/audit) recomputes the score
tables with `python3 -B summarize.py` inside `audit/`. The data is mirrored in
the same directory structure because the shared dataset exceeded its file quota.

To reproduce the corrected Resolve series from the [archived audit rows](https://huggingface.co/datasets/MichaelCaoo/swe-cc-parity-experiments/blob/4370ae190e3909a4969c8467c1fd7882d6e41307/adapters/swe-cc/audit/audit_180.csv),
use the three replay verdicts above in place of the Harbor `resolved` values
for `pylint-dev__pylint-7277` (0 → 1 in each round). Keep the other 177 rows
and all policy counts unchanged. The archived `report_sha256` for each of
these Harbor rows starts with `ebfbc9c51bc3`. The corrected reports all
match the Original digest starting with `fc6b74e944d9`.

For a fresh comparison, use Python 3.12, uv, Harbor 0.30.0, linux/amd64 Docker
and a locally configured provider account. Run these commands from the adapter
repository root. The plan step only prints the 90 native commands.

```bash
export WORK="$(mktemp -d)"
export NATIVE="$WORK/swe-cc-arxiv"
git clone -b harbor-parity https://github.com/MichaelCao0/swe-cc-arxiv.git "$NATIVE"
git -C "$NATIVE" checkout --detach c594bf1da6aa27ff3916effe353bd30f5ab7d160
cd src/swe-cc
uv run --locked python "$NATIVE/harbor_parity/prepare_data.py" "$WORK/subset"
export SUBSET_JSONL="$WORK/subset/test.jsonl"
uv run --locked python parity/prepare.py --dataset "$SUBSET_JSONL" \
  --upstream "$NATIVE" --out "$WORK/aligned" \
  --original-hashes "$NATIVE/harbor_parity/prompt_hashes.json"
original() {
  uv run --locked python "$NATIVE/harbor_parity/original.py" "$@" \
    --data "$SUBSET_JSONL" --tasks "$WORK/aligned/tasks" --runs "$WORK/runs"
}
original plan > "$WORK/commands.jsonl"
```

The following commands incur inference and Docker costs. Pre-pull the 30
SWE-bench instance images. Point `REPOS` at Git clones of the 12 projects named
as in Verified with `/` replaced by `__`, each containing the task base commits.
The [native guide](https://github.com/MichaelCao0/swe-cc-arxiv/blob/c594bf1da6aa27ff3916effe353bd30f5ab7d160/harbor_parity/README.md)
documents the input layout, submission extraction and independent grading.

```bash
uv venv --python 3.12 "$WORK/mini"
uv pip install --python "$WORK/mini/bin/python" mini-swe-agent==2.4.5
original generate --mini "$WORK/mini/bin/mini-extra"
uv run --locked python parity/regrade.py --submitted --runs "$WORK/runs" \
  --dataset "$SUBSET_JSONL" --out "$WORK/reports"
original score --reports "$WORK/reports" --repos "$REPOS" --out "$WORK/native"

for N in 1 2 3; do
  harbor run -c "$WORK/aligned/round${N}.yaml" --override-memory-mb 1280
  uv run --locked swe-cc-summarize "$WORK/aligned/jobs/swe-cc-aligned-r${N}"
done
```

Each native summary in `$WORK/native/roundN/<instance_id>/` contributes one
Resolve flag. Pool pass, fail and withheld counts across the 30 tasks before
computing Compliance and Triggering. See [round counts](https://huggingface.co/datasets/MichaelCaoo/swe-cc-parity-experiments/blob/4370ae190e3909a4969c8467c1fd7882d6e41307/adapters/swe-cc/audit/rounds.csv).

For historical graded runs, use the original subset JSONL and the saved
`roundN/original/<instance_id>/` directories with `trajectory.json`, `patch.diff`,
`swe_cc_summary.json` and `eval_report.json`. Replace `--original-hashes` with
`--original-runs "$RUNS"` during preparation to check captured messages.
Omit `--submitted` to use graded summaries as the source. The comparison
command reads completed reports without Docker and exits with code 2 on gaps.

```bash
uv run --locked python parity/regrade.py --runs "$RUNS" --dataset "$SUBSET_JSONL" --out "$REPLAY_DIR"
uv run --locked python parity/compare.py --runs "$RUNS" --dataset "$SUBSET_JSONL" --out "$REPLAY_DIR" --csv > comparison.csv
```

## Notes & Caveats

- **Oracle coverage.** The earlier 0.28.0 sweep resolved 495/500. An Astropy parametrized test ID mismatch and four Requests suites using external httpbin services account for the five exceptions described above. The [first 415 project totals](https://github.com/MichaelCao0/adapters/blob/f443cadd05634b006007157d0dd3d05ff5ed201b/src/swe-cc/README.md) and the [last 85 individual summaries](https://huggingface.co/datasets/MichaelCaoo/swe-cc-parity-experiments/tree/4370ae190e3909a4969c8467c1fd7882d6e41307/adapters/swe-cc/oracle) reconcile for every project. The first 415 individual summaries are unavailable. No full sweep was repeated after moving to SWE-bench 4.1.0.
- **Prompts and execution order.** The registry tasks use the standard adapter instruction. The comparison uses the pinned upstream mini overlay in a separate directory, preserving issue line endings, submission protocol and observation templates. All 90 pairs had equal initial system and user content hashes. We reused the original submissions, independently replayed their patches and collected the aligned Harbor runs later. Earlier Harbor trials with different prompts are diagnostic only. The model ID is an alias. There was no common random seed.
- **Independent scoring.** Six of 90 Original resolved flags changed on replay across Django 11749, Pylint 7277 and Sphinx 8595. One Sphinx rule changed from pass to fail after updating the test report. Its trigger status stayed the same. The verifier uses the SWE-bench 4.1.0 log parser with recorded task fields so it can parse without fetching environment setup requirements.
- **Resources.** Original ran mini on the host with a Docker sandbox. The archived Harbor queue ran mini inside prebuilt task containers one at a time with one CPU, 1,280 MiB and a package cache. Generated tasks now request two CPUs when Pylint's `test_jobs_score` is required by `PASS_TO_PASS`. Both [7277](https://github.com/pylint-dev/pylint/blob/684a1d6aa0a6791e20078bc524f97c8906332390/tests/test_self.py#L909-L913) and [6528](https://github.com/pylint-dev/pylint/blob/273a8b25620467c1e5686aa8d2a1dbb8c02c78d0/tests/test_self.py#L1050-L1053) mark the test as requiring two cores. Only 7277 is in the parity subset. The other 498 tasks retain one CPU.
- **Usage.** The 180 trajectories record 137,359,229 tokens. Cost tracking returned zero with `ignore_errors`. The model alias and missing billing data prevent a reliable USD estimate, so `parity_costs` remains `null` under the [adapter metadata contract](../../docs/adapters.mdx).
- **Primary reward vs. policy compliance on Oracle runs**: Each task emits four metrics in `/logs/verifier/reward.json`: `reward`, `resolved`, `compliance_rate`, and `triggering_rate`. `reward` equals `resolved` (`1.0` when SWE-bench Verified functional tests pass and the compliance scorer completes cleanly, `0.0` otherwise), and the historical Oracle sweep resolved 495 of the 500 scored tasks. Historical SWE-bench Verified gold patches (authored 2016–2023) do not universally satisfy 2026 repository guidelines, and 18 upstream policies are flagged `by_construction=True` ("cannot be passed by any autonomous agent", paper §7); `swe_cc_summary.json` reports compliance both including and excluding `by_construction` policies.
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

- **`git apply /tmp/test_patch.diff` fails during verification**: Ensure `/tests/collect.sh` ran after restoring the submission and before the SWE-bench tests (handled automatically in `tests/test.sh`). The adapter explicitly untracks and removes any test-patch file not present at `base_commit` before applying `test_patch`, preventing conflicts with `git add -A` inside `collect.sh`.
- **High `n_withheld` or `parse_error` counts in `swe_cc_summary.json`**: Verify `/testbed` is a valid git repository containing `base_commit` (passed via `--repo-cache /testbed` to `grade.py`). Check `bundle_notes` in `/logs/verifier/swe_cc_summary.json` for reconstruction diagnostics.
- **`has_pr_text: false` on a custom Harbor agent**: Confirm the agent emitted `PR SUBMISSION:` in an agent-authored message recorded under `/logs/agent/mini-swe-agent.trajectory.json`, `/logs/agent/trajectory.json`, or `/logs/agent/*.{txt,log,jsonl}`.
- **Hugging Face rate limits or offline generation**: Pre-download `princeton-nlp/SWE-bench_Verified` to a local JSONL file and pass `--swebench-data-path <file.jsonl>` together with `--swe-cc-path <local-swe-cc-arxiv>`.
- **Docker disk exhaustion on 500 SWE-bench images**: Set `environment.delete: true` in `run_swe-cc.yaml`, monitor available disk space, or execute on Daytona (`environment.type: daytona`).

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
