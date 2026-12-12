## MBABench 2.0 → Harbor Adapter

## Overview

MBABench 2.0 asks an agent to do what a junior analyst does: take a business case and a starting
workbook and build a complete, working financial model in Excel. This adapter converts the
**101 public tasks** of [MBABench 2.0](https://github.com/namkoong-lab/MBABench-2.0) (Hugging Face
[`namkoong-lab/MBABench-2.0`](https://huggingface.co/datasets/namkoong-lab/MBABench-2.0), dataset
v1.1) into 101 Harbor tasks, one per upstream `task_id`; no task is excluded.

- **Domain:** financial modelling in Excel (DCF, 3-statement, LBO, debt schedules, bond pricing,
  NAV, comps, forecasting, ...), English. Difficulty: 11 Easy, 40 Medium, 30 Medium-Hard, 20 Hard.
- **Deliverable:** `/workspace/solution.xlsx`, built from `starting_files/<case>.xlsx`, with every
  answer on the workbook's `Questions` sheet as a live formula.
- **Grading:** the official MBABench judge, unmodified: 22 deterministic checks plus a Questions-sheet
  answer check, then a single-pass LLM judge (`openai/gpt-5.6-sol`) over the rest of the 129-criterion
  rubric. Reward = the judge's total score / 100. `MBABENCH_GRADING=accuracy` grades with the answer
  check alone (the paper's Accuracy, no model call), which is the parity metric.
- **What maps from upstream:** upstream runs agents through four surfaces (vendor chat products in a
  browser, Excel add-ins, raw model APIs with an Excel tool server, coding agents in Docker). This
  adapter reproduces the **coding-agent surface** (`coding-agents/`, prompt template v13), the one
  whose agents (Claude Code, Codex) exist in Harbor. Prompt, workspace and grading are unchanged.

## What is MBABench 2.0?

MBABench 2.0 ([arXiv:2610.31711](https://arxiv.org/abs/2610.31711), Columbia Business School,
ESB Reutlingen and TensorBlock) is a benchmark of 101 original spreadsheet-construction tasks. The
hardest is estimated to take a modeller with 3+ years of experience 33 hours. Rather than
fill-in-the-blank edits, agents build a model from scratch, and quality is judged on 129 criteria in
12 categories (Accuracy, Structure, Error Checks, Formulas, Formatting, Potential Dangers,
Assumptions, Flexibility, Documentation, Model Outputs & Executive Summary, Purpose & Scope,
Rounding) that cover readability, maintainability and auditability as well as correctness.

The paper reports two metrics. **Score** is the weighted sum of the criteria an attempt satisfies
(0-100), which is what the released judge records as `total_score`. **Pass Rate** counts an attempt
as passing when it satisfies *Final calculation accuracy* and violates at most k_i criteria per
importance tier (paper, Table 1). The top agent in the paper passes 16% of tasks.

## Adapter Features

- **Pinned, verified data.** Downloads `namkoong-lab/MBABench-2.0` at a pinned revision (v1.1) and
  checks every file of the selected tasks against the dataset's `MANIFEST.json` (size + sha256), as
  upstream's `scripts/download_dataset.py` does. `--dataset-dir` reuses a local copy.
- **Byte-identical prompt.** `instruction.md` is upstream's `PROMPT.md` (system prompt
  `system_prompt_coding_v1` + task template v13 + workspace listing, prompt_version 113). The three
  prompt files are vendored byte-exact under `src/mbabench_2_0/prompts/` with md5 pins (the v13 pin is
  upstream's own). This was checked against upstream's `run_task.stage_attempt` for all 101 tasks:
  `instruction.md` and every file in `/workspace` match byte for byte.
- **Same workspace.** `/workspace` holds `PROMPT.md`, `HOUSE_STANDARDS.md` and
  `starting_files/<case>.xlsx`, exactly what upstream seeds.
- **Agent environment = upstream sandbox.** `node:22-bookworm-slim`, python3 with openpyxl and pandas,
  Debian's `libreoffice-calc`; 4 CPUs, 8 GB, 4-hour agent timeout. Egress during the agent phase is
  restricted to `api.anthropic.com` / `api.openai.com` (Harbor allowlist in place of upstream's
  iptables firewall).
- **Separate verifier with artifact handoff.** `/workspace/solution.xlsx` is collected from the agent
  container (`artifacts`) and graded in a dedicated verifier container built from `tests/Dockerfile`.
  The agent never sees the golden workbook or the judge, and the judge's API key never enters the
  agent container.
- **Official judge, unmodified.** The verifier image downloads upstream at commit
  `d3fc95f7964260759632d2a1a9d729092f26c9bb` and installs the exact locked dependency set of
  upstream's `uv.lock` (the root workspace environment `setup.sh` creates). It also installs
  **LibreOffice 25.8.7**, the build the judge's LibreOffice gap list was verified against (Debian's 7.4
  cannot evaluate XLOOKUP, LET or FILTER). `tests/mbabench_verifier.py`:
  1. validates the delivery like upstream's `coding_agent/validate.py`: the file exists, opens with
     openpyxl, has at least one sheet and differs from every seeded input. Otherwise the reward is 0;
  2. records it as an upstream attempt row (`task_attempts.jsonl`) and runs upstream's
     `judge/main_scripts/grade.py --all --model openai/gpt-5.6-sol` against a data root holding only
     this task. That covers the deterministic checks, the harness answer check
     (`--accuracy-check harness`), judge v15 with prompt template 8, rubric_9 + weights, and the
     automatic LibreOffice recalculation for workbooks saved without cached values (anything written
     by openpyxl);
  3. writes `total_score / 100` to `/logs/verifier/reward.txt`, plus `mbabench_result.json` (category
     scores, judge version, cost) and the grading's evidence (`grading/`: scores, verdicts,
     deterministic checks, judge conversation).
- **Failures are not scores.** If the judge cannot finish (API error, LibreOffice unavailable, a
  grading marked failed), the verifier exits non-zero without a reward, so Harbor reports a verifier
  error. Upstream re-runs such gradings instead of scoring them.
- **Oracle.** `solve.sh` copies the golden workbook. A delivery byte-identical to the golden scores
  1.0 without a judge call (`MBABENCH_ORACLE_SHORTCIRCUIT=1`, the default). Set it to `0` to grade the
  golden with the real judge.
- **Accuracy mode.** With `MBABENCH_GRADING=accuracy` the verifier runs
  `grade.py --all --nocall --det-checks off`: upstream's harness answer check alone, with no model call
  and no API key. Reward = its `fraction_correct`, the share of Questions-sheet answers that match the
  golden workbook (the paper's Accuracy); 0 when the answer check cannot read the delivery's answers.
  `grading/answer_check.json` keeps the per-question verdicts.
- **Parity subset.** `--split parity` generates 10 tasks (18, 31, 38, 47, 48, 63, 67, 75, 78, 98),
  stratified by difficulty in proportion to the full set (Easy 1, Medium 4, Medium-Hard 3, Hard 2;
  one `random.Random(2026)` sampling each stratum in turn). Tasks 83, 85, 89, 99 and 101, whose
  multi-million-cell workbooks take hours to grade, are left out of the draw.

## Generated Task Structure

```
datasets/mbabench-2-0/
└── mbabench-2-0-task-<N>/                  # N = upstream task_id (1-101)
    ├── task.toml                           # name namkoong-lab/mbabench-2-0-task-<N>; separate verifier; artifacts
    ├── instruction.md                      # == upstream PROMPT.md (prompt_version 113)
    ├── environment/
    │   ├── Dockerfile                      # agent image (mirror of the upstream coding sandbox)
    │   └── workspace/                      # copied to /workspace
    │       ├── PROMPT.md
    │       ├── HOUSE_STANDARDS.md
    │       └── starting_files/<case>.xlsx
    ├── solution/
    │   ├── solve.sh                        # cp golden.xlsx -> /workspace/solution.xlsx
    │   └── golden.xlsx
    └── tests/                              # build context of the verifier image
        ├── Dockerfile                      # LibreOffice 25.8.7 + upstream judge at the pinned commit
        ├── test.sh
        ├── mbabench_verifier.py
        ├── task_config.json                # seeded-file and golden sha256, prompt_version
        └── data/tasks/task_id=<N>/         # the judge's data root for this task (as downloaded)
            ├── task.json
            ├── rubric_suitability.json
            ├── starting_files/<case>.xlsx
            └── solution_files/<case> - Solution.xlsx
```

Adapter code:

```
src/mbabench-2-0/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_mbabench-2-0.yaml
└── src/mbabench_2_0/
    ├── adapter.py                          # download, verify, generate
    ├── main.py                             # CLI
    ├── prompts/                            # byte-exact upstream prompt files (md5-pinned)
    └── task-template/                      # task.toml, instruction.md, environment/, solution/, tests/
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published ([harbor-datasets#338](https://github.com/harbor-framework/harbor-datasets/pull/338)):

```bash
# Oracle
harbor run -d namkoong-lab/mbabench-2-0

# An agent (needs the agent's key and OPENAI_API_KEY for the judge)
export OPENAI_API_KEY=...            # judge; OPENAI_BASE_URL for a compatible proxy
harbor run -d namkoong-lab/mbabench-2-0 -a claude-code -m anthropic/claude-haiku-4-5-20251001

# Parity subset
harbor run -d namkoong-lab/mbabench-2-0@parity -a claude-code -m anthropic/claude-haiku-4-5-20251001
```

### Using Job Configurations

```bash
# Oracle (default agent in the config)
harbor run -c src/mbabench-2-0/run_mbabench-2-0.yaml

# Local dataset path
harbor run -p datasets/mbabench-2-0 -a oracle
```

`run_mbabench-2-0.yaml` holds commented `claude-code` and `codex` blocks. The `claude-code` block is
the parity agent: Claude Code 2.1.251 on `deepseek-v4.1-flash` through the `app.ppapi.ai` gateway,
with the environment of the original side's cohort (upstream harness defaults, identity pins,
telemetry switches).

### Running Individual Trial

```bash
harbor trial start -p datasets/mbabench-2-0/mbabench-2-0-task-1 -a oracle
harbor trial start -p datasets/mbabench-2-0/mbabench-2-0-task-1 -a claude-code \
    -m anthropic/claude-haiku-4-5-20251001
```

Judge settings are read from the host when the verifier starts (`[verifier.env]`):

| Variable | Default | Meaning |
|---|---|---|
| `OPENAI_API_KEY` | (empty) | Judge key; not needed for oracle runs |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible endpoint for the judge |
| `MBABENCH_JUDGE_MODEL` | `openai/gpt-5.6-sol` | Grader label from upstream `judge/judge_identities.yaml` |
| `MBABENCH_ORACLE_SHORTCIRCUIT` | `1` | `0` grades a golden delivery with the judge |
| `MBABENCH_GRADING` | `judge` | `accuracy` grades with the answer check alone (no model call, no key) |

## Usage: Create Task Directories

```bash
cd src/mbabench-2-0
uv sync

uv run mbabench-2-0 --output-dir ../../datasets/mbabench-2-0                  # all 101 tasks
uv run mbabench-2-0 --output-dir ../../datasets/mbabench-2-0 --split parity   # 10-task parity subset
uv run mbabench-2-0 --output-dir /tmp/mbabench --task-ids 1 85 --overwrite    # selected tasks
uv run mbabench-2-0 --dataset-dir /path/to/MBABench-2.0/data --output-dir ... # local dataset copy
```

| Flag | Meaning |
|---|---|
| `--output-dir` | Where tasks are written (default `datasets/mbabench-2-0` at the repo root) |
| `--limit N` | First N tasks by upstream id (after `--split` / `--task-ids`) |
| `--overwrite` | Regenerate existing task directories (otherwise they are skipped) |
| `--task-ids` | Upstream task ids (1-101) |
| `--split` | `full` (default) or `parity` |
| `--dataset-dir` | Use a local dataset copy (holding `MANIFEST.json` and `tasks/`) instead of downloading |

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Performance | Harbor Performance |
|-------|-------|--------|----------------|--------------|----------------------|--------------------|
| claude-code@2.1.251 | deepseek-v4-1-flash-261017 | Accuracy | 3 | 10 of 101 (9.9%) | 0.6788 ± 0.0238 | 0.7255 ± 0.0344 |

Scores are mean ± sample SEM over runs. Per run: original 0.6452, 0.6664, 0.7248; Harbor 0.6752,
0.7102, 0.7912. The run ranges overlap (0.6452-0.7248 and 0.6752-0.7912). The per-task MSE between
the two sides' three-run means is 0.0132.

| Task | 18 | 31 | 38 | 47 | 48 | 63 | 67 | 75 | 78 | 98 |
|---|---|---|---|---|---|---|---|---|---|---|
| Original (3-run mean) | 0.929 | 0.911 | 0.476 | 0.778 | 0.350 | 1.000 | 0.010 | 1.000 | 0.823 | 0.511 |
| Harbor (3-run mean) | 1.000 | 0.911 | 0.457 | 0.833 | 0.473 | 1.000 | 0.333 | 1.000 | 0.780 | 0.467 |

The per-task differences run both ways. The largest is task 67, where one Harbor run answered all
35 questions correctly and the other five attempts across both sides scored 0-0.03.

**Setup (identical on both sides):**

- Agent: Claude Code 2.1.251, the Claude Code pin of upstream's sandbox image `v2`.
- Model: `deepseek-v4.1-flash` through the `app.ppapi.ai` gateway, which served it as
  `deepseek-v4-1-flash-261017` on both sides. Effort is unset. The env is upstream's
  `CLAUDE_HARNESS_ENV`, its telemetry switches and the long-turn pins
  (`CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000`, `API_TIMEOUT_MS=3600000`). Every Claude Code model alias and
  the subagent model resolve to the run's model, and background tasks are on (what Harbor's
  `claude-code` agent sets for a custom base URL).
- Prompt v13 (`prompt_version` 113), the same workspace, a 4-hour wall clock, 4 CPUs / 8 GB, egress
  limited to the gateway.
- Subset: `--split parity`, 10 tasks stratified by difficulty (see Adapter Features).
- Metric: **Accuracy**, the paper's numerical-accuracy metric. It is the share of Questions-sheet
  answers that match the golden workbook (`fraction_correct` of upstream's harness answer check), with
  0 for an attempt without a gradable workbook, averaged over the 10 tasks. Both sides are graded by
  the unmodified judge at `d3fc95f` with `grade.py --all --nocall --det-checks off` in the same
  container (LibreOffice 25.8.7). The Harbor verifier does this with `MBABENCH_GRADING=accuracy`.
  The LLM-judged Score (the default reward) was not used for parity: the cheaper graders available
  (`gemini-2.5-flash-lite`, `gpt-4.1-mini`) do not finish the 129-criterion rubric, and the pinned
  `openai/gpt-5.6-sol` costs about $3.6 per grading.

**Infrastructure failures** were re-run on both sides, never scored:

- Harbor run 1, tasks 47, 48 and 78: the Claude Code download failed during agent setup.
- Original run 1, task 78: the operator killed the container while the agent was working, and two
  re-runs were then cut off by host sleep and gateway 503s.
- Original run 3, tasks 78 and 98: the agent was cut off when the host slept.
- A first run 2 on both sides was aborted when the host slept and lost network. It was discarded and
  re-run in full.

The deprecated original-side rows keep their reasons in `task_attempts.jsonl`. The total parity cost
was about $7.50 of gateway spend; grading is free.

**Reproduce the original side** with the fork's `harbor-parity` branch (`parity/README.md` there):

```bash
git clone -b harbor-parity https://github.com/ayush1298/MBABench-2.0 && cd MBABench-2.0
./setup.sh   # then download the dataset at the adapter's pinned revision into data/
docker build --build-arg CLAUDE_CODE_VERSION=2.1.251 --build-arg CODEX_VERSION=0.155.1 \
    -t mbabench-coding-agent:parity coding-agents/docker/
GATEWAY_API_KEY=... parity/run_original.sh 1 3                 # run 1, three attempts at a time
JUDGE_IMAGE=<judge image> parity/grade_original.sh 1            # writes outputs/parity/run1/accuracy.json
```

`<judge image>` is this adapter's verifier image, built from a generated task's `tests/` directory
(`docker build -t mbabench-judge:d3fc95f datasets/mbabench-2-0-parity/mbabench-2-0-task-31/tests`).

**Reproduce the Harbor side** with the `claude-code` block of `run_mbabench-2-0.yaml`:

```bash
cd src/mbabench-2-0 && uv run mbabench-2-0 --split parity --output-dir ../../datasets/mbabench-2-0-parity
cd ../.. && export ANTHROPIC_BASE_URL=https://app.ppapi.ai ANTHROPIC_API_KEY=... \
    MBABENCH_GRADING=accuracy CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000
harbor run -p datasets/mbabench-2-0-parity -a claude-code -m deepseek-v4.1-flash \
    --ak version=2.1.251 -n 3   # plus the env and extra_allowed_hosts of the yaml block
```

Links: original benchmark <https://github.com/namkoong-lab/MBABench-2.0> · original-side fork
<https://github.com/ayush1298/MBABench-2.0/tree/harbor-parity> · adapter PR
<https://github.com/harbor-index/adapters/pull/8> · dataset PR
<https://github.com/harbor-framework/harbor-datasets/pull/338> · parity upload
<https://huggingface.co/datasets/harborframework/parity-experiments/discussions/342> (the shared repository is
over the Hub's file limit, so the files are mirrored at a pinned commit:
<https://huggingface.co/datasets/AyushM6/mbabench-2-0-parity-experiments/tree/36b7914d59d2b2556c38dd9a0763723694668a01/adapters/mbabench-2-0>).

## Notes & Caveats

- **Redistribution terms are unconfirmed.** The code is Apache-2.0, but the Hugging Face dataset card
  says `license: other` and names no terms. Each generated task embeds the starting and golden
  workbooks, so confirm with the authors that they may be republished before registering the dataset.
- **Metric.** The reward is the official harness's Score (`total_score / 100`); parity uses Accuracy
  (`MBABENCH_GRADING=accuracy`, see Parity), which needs no LLM judge. The paper's headline Pass Rate
  needs each criterion's importance tier, which the released judge does not ship (`rubric_9.json` has
  none), so it is not computed here. Confirm with the authors whether Pass Rate must be reported.
- **Oracle short-circuit.** Goldens predate some house-standard checks (the deterministic checks fail
  several on task 1's golden, e.g. fonts, zoom, A1 cursor), so the real judge does not give a golden
  100. The 100% oracle therefore relies on the hash short-circuit, as FinanceAgent's oracle does.
  `MBABENCH_ORACLE_SHORTCIRCUIT=0` exercises the real judge on goldens.
- **House standards file.** The v13 coding pipeline stages
  `coding-agents/coding_agent/prompts/house_standards_v1.md` (dated September 2026). Its comment says
  it is a byte-identical copy of `house_standards/House_Standards_v1.md`, but at the pinned commit
  the latter is a different, October 2026 revision. The adapter ships what the coding pipeline
  actually stages; worth raising upstream.
- **Dataset repo id.** Upstream's `scripts/download_dataset.py` defaults to `namkoong-lab/MBABench`,
  which does not resolve publicly; the dataset lives at `namkoong-lab/MBABench-2.0` (pass `--repo`).
- **Deviations from the upstream coding runner:**
  - Egress is enforced by Harbor's allowlist instead of the in-container iptables firewall; the image
    omits iptables, ipset and dnsutils and adds curl for Harbor's agent installers.
  - Upstream runs the agent CLI as the unprivileged `agent` user (uid 1001); Harbor runs it as the
    container's default user.
  - Upstream records each API call through a trajectory relay; Harbor records trajectories itself.
    When a provider cuts a reply stream midway, Claude Code behind upstream's relay stops with
    `InvalidHTTPResponse`, which upstream records as an agent failure. Treat such attempts as
    infrastructure failures and re-run them, as the parity runs did.
  - Harbor installs Claude Code with its native installer (`bootstrap.sh <version>`); upstream's image
    installs the same version from npm.
  - openpyxl and pandas are unpinned in the agent image, as upstream; build both sides' images at the
    same time for parity.
  - Upstream's `needs_review` holds (no `solution.xlsx` but another new workbook; optional fast-success
    guard, off by default) are left for a human. In Harbor such a delivery scores 0.
  - An attempt rejected by delivery validation (missing, unreadable or copied-input workbook) scores 0.
    Upstream records it as `agent_failed` without a grading; confirm with the authors that the paper
    counts these as 0.
- **One performance-only patch to the judge.** The deterministic check *Negatives in parentheses*
  (`judge/detchecks/checks/c65.py`, `_commit`) finds each failing block's first cell by scanning
  every failing cell on the sheet. That is quadratic, and on the multi-million-cell workbooks
  (tasks 85, 89 and 99, with 5-10M cells) it ran for over 80 minutes without finishing. Upstream's
  `group_cells()` only produces fully populated rectangles that cover each cell once, so that cell is
  always the block's top-left corner. `tests/Dockerfile` replaces the scan with that direct lookup,
  which returns the same cell, so every verdict and message is unchanged. The build fails if the
  upstream line ever differs. This should be reported upstream.
- **LibreOffice gaps are upstream behaviour.** Many goldens use dynamic-array spill references
  (`A1#`, `ANCHORARRAY`), which LibreOffice 25.8 cannot evaluate. The judge knows these as gap cells.
  Agent workbooks written by openpyxl have no cached values, so the judge recalculates them in
  LibreOffice, and constructs LibreOffice cannot compute surface the same way they do upstream.
  Checked in the verifier image: LibreOffice agrees with Excel's cached values on 580/580 formula
  cells of the gap-free goldens, and the judge detects the version as 25.8.
- **Cost and time.** Upstream quotes about $3.5 and 2 minutes per grading with `openai/gpt-5.6-sol`.
  Three tasks have multi-million-cell workbooks and grade far slower. Measured locally on their goldens,
  with the patch above and before any model call (2 CPUs, 8 GB): task 83 (1.7M cells) 9 min, task 85
  (7.8M) 46 min, task 89 (5.2M) 107 min. The verifier timeout is therefore 3 h; it is a cap, so
  typical tasks are unaffected.
- **Task 99 gets a 48 GB verifier.** Its golden has ~10M cells. Before the judge call, also under
  `--nocall`, upstream's `grade.py` exports every sheet of the delivered and golden workbooks to CSV,
  and that step needs far more than the default 8 GB. Grading the golden on a 1.8 TB Slurm node (the
  same LibreOffice 25.8.7 and judge environment as the verifier image, installed natively), with
  memory summed over the whole process tree every 2 s:

  | Mode | Peak memory | Time |
  |---|---|---|
  | `MBABENCH_GRADING=accuracy` (answer check, then the CSV export) | 36.9 GB | 57 min |
  | Default path without the model call (21 deterministic checks, answer check, CSV export) | 33.4 GB | 57 min |

  The answer check alone peaks at 26.5 GB, and the deterministic checks take 75 s. `adapter.py`
  (`VERIFIER_MEMORY_MB`) therefore gives task 99 `memory_mb = 49152` (~30% headroom); every other
  task keeps 8 GB. Task 101, the next-largest golden (26 MB), peaks at about 3 GB the same way (8 and
  14 min), so it needs no override. Task 99 can only be graded where a 48 GB container is allowed
  (not a 16 GB Docker Desktop). The oracle still passes there through the hash short-circuit.
- **Size.** Each task carries its starting workbook twice (`environment/`, `tests/`) and its golden
  twice (`solution/`, `tests/`); the generated 101-task dataset is about 740 MB.

## Installation / Prerequisites

- Docker (or a cloud environment such as Daytona that supports network allowlists and separate
  verifier environments).
- Harbor CLI: `uv tool install harbor`.
- Python 3.12+ and `uv` for the adapter: `cd src/mbabench-2-0 && uv sync`.
- Network access to Hugging Face for task generation, and to GitHub and documentfoundation.org when the
  verifier image builds.
- API keys: the agent's provider key, and `OPENAI_API_KEY` (optionally `OPENAI_BASE_URL`) for the judge.
  Oracle runs need neither.

## Troubleshooting

- **Verifier error with no reward:** the grading did not complete. `verifier/test-stdout.txt` holds
  `grade.py`'s log; check the judge key and endpoint (`OPENAI_API_KEY`, `OPENAI_BASE_URL`) and the
  grader label.
- **Agent cannot reach its API:** the agent phase is allowlisted to `api.anthropic.com` and
  `api.openai.com`. Add a proxy host with the agent's `extra_allowed_hosts` in the job config.
- **Slow or stalled grading on big workbooks:** the judge runs one LibreOffice at a time and waits
  for at least 25% free memory (upstream `det_checks` guard). Lower `n_concurrent_trials` or give the
  verifier more memory (`[verifier.environment] memory_mb`).
- **Verifier image build fails downloading LibreOffice:** the build fetches
  `LibreOffice_25.8.7.3_Linux_<arch>_deb.tar.gz` from `downloadarchive.documentfoundation.org`
  (x86-64 and aarch64 are supported).

## Citation

```bibtex
@misc{poeltl2026mbabench2,
  title         = {MBABench-2.0: Evaluating AI Agents on Constructing Financial Spreadsheets Beyond Simple Verifiability},
  author        = {Poeltl, Julian and Yen, Thomson and Shea, Patrick and Varma, Shubham Anil and Rastogi, Dhruv and Chen, Zihao and Zhang, Mengshi and Namkoong, Hongseok},
  year          = {2026},
  eprint        = {2610.31711},
  archivePrefix = {arXiv},
  url           = {https://arxiv.org/abs/2610.31711}
}
```

## Authors & Contributions

This adapter is developed and maintained by ayush1298 (munotayush6@kgpian.iitkgp.ac.in).

**Issues and Contributions:**
- Submit issues and pull requests to the main repository.
- Follow the project's coding style and commit guidelines.

## Acknowledgement

MBABench 2.0 tasks, golden solutions, rubric and judge are by the MBABench 2.0 authors (Columbia
Business School, ESB Reutlingen, TensorBlock) and released through Snorkel Open Benchmarks.
