# MBABench 2.0 → Harbor Adapter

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
- **Grading:** the official MBABench judge at a pinned commit. Its only change is a performance-only
  patch to one deterministic check, which the default mode never runs (see Notes & Caveats). By
  default the reward is **Accuracy**: the
  share of Questions-sheet answers that match the golden workbook, from the judge's harness answer
  check, with no model call and no API key. This is the paper's Accuracy metric and the metric the
  parity experiment validates. `MBABENCH_GRADING=judge` instead runs the full grading: 22 deterministic
  checks, the answer check and a single-pass LLM judge (`openai/gpt-5.6-sol`) over the 129-criterion
  rubric, with reward = the paper's Score / 100. That mode is optional and not covered by parity.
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
- **Official judge, pinned.** The verifier image downloads upstream at commit
  `d3fc95f7964260759632d2a1a9d729092f26c9bb`, applies the one performance-only patch to the
  deterministic check c65 (see Notes & Caveats), and installs the exact locked dependency set of
  upstream's `uv.lock` (the root workspace environment `setup.sh` creates). It also installs
  **LibreOffice 25.8.7**, the build the judge's LibreOffice gap list was verified against (Debian's 7.4
  cannot evaluate XLOOKUP, LET or FILTER). `tests/mbabench_verifier.py`:
  1. validates the delivery like upstream's `coding_agent/validate.py`: the file exists, opens with
     openpyxl, has at least one sheet and differs from every seeded input. Otherwise the reward is 0;
  2. records it as an upstream attempt row (`task_attempts.jsonl`) and runs upstream's
     `judge/main_scripts/grade.py --all` against a data root holding only this task;
  3. writes the reward to `/logs/verifier/reward.txt`, plus `mbabench_result.json` and the grading's
     evidence (`grading/`).
- **Grading modes** (`MBABENCH_GRADING`):
  - `accuracy` (**default**, parity-validated): `grade.py --all --nocall --det-checks off`, i.e. the
    harness answer check alone, with no model call and no API key. Reward = its `fraction_correct`, the
    share of Questions-sheet answers that match the golden workbook (the paper's Accuracy); 0 when the
    answer check cannot read the delivery's answers. `grading/answer_check.json` keeps the
    per-question verdicts.
  - `judge` (optional, not covered by parity): `grade.py --all --model openai/gpt-5.6-sol`, i.e. the
    deterministic checks, the harness answer check (`--accuracy-check harness`), judge v15 with prompt
    template 8, rubric_9 + weights, and the automatic LibreOffice recalculation for workbooks saved
    without cached values. Reward = `total_score / 100` (the paper's Score); `mbabench_result.json`
    carries category scores, judge version and cost. Needs `OPENAI_API_KEY`, and costs about $3.6 per
    grading upstream.
- **Failures are not scores.** If the grading cannot finish (API error, LibreOffice unavailable, a
  grading marked failed, an answer check that crashes or cannot read the golden workbook), the
  verifier exits non-zero without a reward, so Harbor reports a verifier error. Upstream re-runs such
  gradings instead of scoring them. A delivery without findable answers is the agent's failure and
  scores 0.
- **Oracle.** `solve.sh` copies the golden workbook. A delivery byte-identical to the golden scores
  1.0 without grading (`MBABENCH_ORACLE_SHORTCIRCUIT=1`, the default), which only saves time.
  `MBABENCH_ORACLE_SHORTCIRCUIT=0` sends the golden through the grader like any attempt (see Notes &
  Caveats for both results).
- **Parity subset.** `--split parity` generates 10 tasks (18, 31, 38, 47, 48, 63, 67, 75, 78, 98),
  stratified by difficulty in proportion to the full set (Easy 1, Medium 4, Medium-Hard 3, Hard 2;
  one `random.Random(2026)` sampling each stratum in turn). Tasks 83, 85, 89, 99 and 101, the five
  largest workbooks, are left out of the draw because they are the slowest to grade (up to 107 minutes
  each before the judge's model call, see Notes & Caveats).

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

# An agent; the default Accuracy reward needs only the agent's key
harbor run -d namkoong-lab/mbabench-2-0 -a claude-code -m anthropic/claude-haiku-4-5-20251001

# Optional: the LLM-judged Score instead (not covered by parity)
export MBABENCH_GRADING=judge OPENAI_API_KEY=...   # OPENAI_BASE_URL for a compatible proxy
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

Grading settings are read from the host when the verifier starts (`[verifier.env]`):

| Variable | Default | Meaning |
|---|---|---|
| `MBABENCH_GRADING` | `accuracy` | `accuracy`: the answer check alone (parity-validated, no key); `judge`: the LLM-judged Score |
| `MBABENCH_ORACLE_SHORTCIRCUIT` | `1` | `0` grades a golden delivery like any attempt |
| `OPENAI_API_KEY` | (empty) | Judge key; only for `MBABENCH_GRADING=judge` |
| `OPENAI_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible endpoint for the judge |
| `MBABENCH_JUDGE_MODEL` | `openai/gpt-5.6-sol` | Grader label from upstream `judge/judge_identities.yaml` |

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
| claude-code@2.1.251 | deepseek-v4-1-flash-261017 | Accuracy | 3 | 10 of 101 (9.9%) | 0.6861 ± 0.0230 | 0.7257 ± 0.0342 |

Scores are mean ± sample SEM over runs. The run ranges overlap (0.6452-0.7248 and 0.6757-0.7912), and
the per-task MSE between the two sides' means is 0.0158.

| Run | Original | Harbor |
|---|---|---|
| 1 | 0.6452 | 0.6757 (incomplete, 9 of 10 tasks) |
| 2 | 0.6882 (incomplete, 9 of 10 tasks) | 0.7102 |
| 3 | 0.7248 | 0.7912 |

Each incomplete run leaves out one task 78 attempt that an infrastructure failure interrupted (see
below). The result does not depend on how those two attempts are treated:

| Sensitivity check | Original | Harbor | MSE | Ranges overlap |
|---|---|---|---|---|
| All ten tasks, interrupted attempts scored as delivered | 0.6788 ± 0.0238 | 0.7255 ± 0.0344 | 0.0132 | yes |
| Task 78 left out of every run | 0.6627 ± 0.0286 | 0.7194 ± 0.0426 | 0.0145 | yes |

Each workbook has one vote in a run's mean, however many questions it asks: in run 3 Harbor matched
fewer answers than the original side (345 vs 348 of 480) but scores higher.

| Task | 18 | 31 | 38 | 47 | 48 | 63 | 67 | 75 | 78 | 98 |
|---|---|---|---|---|---|---|---|---|---|---|
| Original (mean) | 0.929 | 0.911 | 0.476 | 0.778 | 0.350 | 1.000 | 0.010 | 1.000 | 1.000 | 0.511 |
| Harbor (mean) | 1.000 | 0.911 | 0.457 | 0.833 | 0.473 | 1.000 | 0.333 | 1.000 | 0.835 | 0.467 |

Task 78 averages two attempts per side, every other task three. The per-task differences run both ways.
The largest is task 67, where one Harbor run answered all 35 questions correctly and the other five
attempts across both sides scored 0-0.03. That task alone accounts for 3.2 of the 4.0 points between
the two means.

**Setup (identical on both sides, except the egress hosts noted below):**

- Agent: Claude Code 2.1.251, the Claude Code pin of upstream's sandbox image `v2`, with the same 25
  tools on both sides. They include WebSearch and WebFetch, which no attempt called.
- Harbor 0.23.0 ran the Harbor side. Since 0.25.0, Harbor removes WebSearch and WebFetch from Claude
  Code when the agent phase is not on a public network, as here. On current Harbor, pass
  `disable_web_search=false` to keep the tool list of the parity runs; 0.23 rejects that option.
  Use it only to reproduce parity: the golden workbooks are public on Hugging Face, so an agent with
  web tools could look them up. (No parity attempt on either side called WebSearch or WebFetch.)
- Model: `deepseek-v4.1-flash` through the `app.ppapi.ai` gateway, which served it as
  `deepseek-v4-1-flash-261017` on both sides. Effort is unset. The env is upstream's
  `CLAUDE_HARNESS_ENV`, its telemetry switches and the long-turn pins
  (`CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000`, `API_TIMEOUT_MS=3600000`). Every Claude Code model alias and
  the subagent model resolve to the run's model, as Harbor's `claude-code` agent sets them for a custom
  base URL. Background tasks are on, which is Claude Code's default. (Harbor 0.23.0 and the fork also
  set `FORCE_AUTO_BACKGROUND_TASKS` and `ENABLE_BACKGROUND_TASKS`; Harbor 0.24.0 dropped both because
  Claude Code no longer reads them.)
- Prompt v13 (`prompt_version` 113), the same workspace, a 4-hour wall clock, 4 CPUs / 8 GB.
- Egress: the original side could reach only the gateway. The Harbor side could reach the gateway plus
  the template's two vendor hosts (`api.anthropic.com`, `api.openai.com`).
- Subset: `--split parity`, 10 tasks stratified by difficulty (see Adapter Features).
- Metric: **Accuracy**, the paper's numerical-accuracy metric. It is the share of Questions-sheet
  answers that match the golden workbook (`fraction_correct` of upstream's harness answer check), with
  0 for an attempt without a gradable workbook, averaged over the run's tasks. Both sides are graded by
  the judge at `d3fc95f` with `grade.py --all --nocall --det-checks off` in the same container
  (LibreOffice 25.8.7). The deterministic checks, the only code the adapter patches, do not run in
  this mode, so both sides run identical grading code. This is the Harbor verifier's default mode
  (`MBABENCH_GRADING=accuracy`).
  The LLM-judged Score (`MBABENCH_GRADING=judge`) was not used for parity, so that mode is optional and
  unvalidated: the cheaper graders available (`gemini-2.5-flash-lite`, `gpt-4.1-mini`) do not finish the
  129-criterion rubric, and the pinned `openai/gpt-5.6-sol` costs about $3.6 per grading (about $216 to
  grade the 60 parity attempts).

**Infrastructure failures** were re-run on both sides:

- Harbor run 1, tasks 47, 48 and 78: the Claude Code download failed during agent setup.
- Original run 1, task 78: the operator killed the container while the agent was working, and two
  re-runs were then cut off by host sleep and gateway 503s.
- Original run 3, tasks 78 and 98: the agent was cut off when the host slept.
- A first run 2 on both sides was aborted when the host slept and lost network. It was discarded and
  re-run in full.

Two more attempts, one per side and both on task 78, ended on an API error after the host had slept
during the run, with a workbook already saved: Harbor run 1 (0.67, `UnknownApiError`) and original run 2
(0.47, `InvalidHTTPResponse`). Their records are kept, but the primary numbers leave both scores out.

Both were re-run on 2026-12-17, but the re-runs are not counted either. The gateway had moved
`deepseek-v4.1-flash` to a newer snapshot, `deepseek-v4-1-flash-261214`, and no longer serves
`-261017`, the snapshot of every counted attempt. On the new snapshot the Harbor attempt scored 1.0, and
the original attempt stopped on `InvalidHTTPResponse` before it saved a workbook.

The deprecated original-side rows keep their reasons in `task_attempts.jsonl`. The total parity cost
was about $7.50 of gateway spend; grading is free. The per-attempt `cost` fields in the artifacts are
Claude Code's own estimates at Claude list prices, not gateway spend.

Since the parity runs, the gateway has replaced the model snapshot (see above), so a reproduction through
it runs on a different model.

**Reproduce the original side** with the fork at commit `3f84059` (`parity/README.md` there):

```bash
git clone https://github.com/ayush1298/MBABench-2.0 && cd MBABench-2.0
git checkout 3f84059f8c5710e79437bde8dcd75e029516a05b
./setup.sh   # then download the dataset at the adapter's pinned revision into data/
docker build --build-arg CLAUDE_CODE_VERSION=2.1.251 --build-arg CODEX_VERSION=0.155.1 \
    -t mbabench-coding-agent:parity coding-agents/docker/
GATEWAY_API_KEY=... parity/run_original.sh 1 3                 # run 1, three attempts at a time
JUDGE_IMAGE=<judge image> parity/grade_original.sh 1            # writes outputs/parity/run1/accuracy.json
uv run python parity/collect_accuracy.py outputs/parity/run2 --exclude 78   # how run 2's 0.6882 was computed
```

`<judge image>` is this adapter's verifier image, built from a generated task's `tests/` directory
(`docker build -t mbabench-judge:d3fc95f datasets/mbabench-2-0-parity/mbabench-2-0-task-31/tests`).

**Reproduce the Harbor side** with the `claude-code` block of `run_mbabench-2-0.yaml`:

```bash
cd src/mbabench-2-0 && uv run mbabench-2-0 --split parity --output-dir ../../datasets/mbabench-2-0-parity
cd ../.. && export ANTHROPIC_BASE_URL=https://app.ppapi.ai ANTHROPIC_API_KEY=... \
    CLAUDE_CODE_MAX_OUTPUT_TOKENS=128000
# Harbor 0.23 (the parity version) rejects disable_web_search: leave that flag out there.
harbor run -p datasets/mbabench-2-0-parity -a claude-code -m deepseek-v4.1-flash \
    --ak version=2.1.251 --ak disable_web_search=false \
    -n 3   # plus the env and extra_allowed_hosts of the yaml block
```

Links: original benchmark <https://github.com/namkoong-lab/MBABench-2.0> · original-side fork
<https://github.com/ayush1298/MBABench-2.0/tree/3f84059f8c5710e79437bde8dcd75e029516a05b> · adapter PR
<https://github.com/harbor-index/adapters/pull/8> · dataset PR
<https://github.com/harbor-framework/harbor-datasets/pull/338> · parity upload
<https://huggingface.co/datasets/harborframework/parity-experiments/discussions/342> (the shared repository is
over the Hub's file limit, so the files are mirrored at a pinned commit:
<https://huggingface.co/datasets/AyushM6/mbabench-2-0-parity-experiments/tree/786d94e3aad5b5fe965bb5b8e9e5c7d5d2d61176/adapters/mbabench-2-0>).

## Notes & Caveats

- **License and redistribution.** The upstream code (agent pipelines and judge) is Apache-2.0
  (`LICENSE` in the repository). The Hugging Face dataset card declares `license: other` and states no
  terms, and neither the card nor the repository grants or restricts redistribution of the task
  workbooks. Each generated task embeds the starting and golden workbooks. The authors have not
  confirmed redistribution, so the dataset PR is pending that confirmation or the Harbor team's
  decision.
- **Metric.** The default reward is Accuracy (`MBABENCH_GRADING=accuracy`), the metric the parity
  experiment validates. The paper's Score is available as `MBABENCH_GRADING=judge`, but it has no
  parity evidence. The paper's headline Pass Rate needs each criterion's importance tier, which the
  released judge does not ship (`rubric_9.json` has none), so it is not computed here.
- **What Accuracy does not check.** Accuracy compares answer values only. The prompt asks for live
  formulas, but an answer typed in as a constant still counts as a match, as in upstream's
  `fraction_correct`. Upstream counts such answers separately (`n_hardcoded`), and they fail its
  *Final calculation accuracy* criterion in judge mode. The verifier reports `n_hardcoded` in
  `mbabench_result.json` and does not change the reward. None of the answers in the 60 parity attempts was
  hardcoded.
- **Oracle results.** With the hash short-circuit (the default) the oracle scores 1.0 on all 101
  tasks. With `MBABENCH_ORACLE_SHORTCIRCUIT=0` every golden is graded like an attempt (accuracy, the
  default mode): 99 of 100 tasks score 1.0, all with status `graded`. Task 99 was left out of that
  Docker run (it needs a 48 GB verifier, see below), and task 84 cannot be graded (see below). The
  LLM-judged Score (`MBABENCH_GRADING=judge`) would not give goldens 100: they predate some
  house-standard checks (the deterministic checks fail several on task 1's golden, e.g. fonts, zoom,
  A1 cursor).
- **Infrastructure failures score 0.** The verifier sees only the delivered workbook, not the agent's
  transcript. A trial cut off by a provider outage, rate limit or sandbox error before it saved a
  workbook therefore scores 0, where upstream's `validate.py` would record it as `infra_failure` and
  not score it. Re-run such trials (Harbor's retry options, or by hand) before comparing a Harbor
  score with upstream's. The parity runs re-ran such attempts, or left them out where that was not
  possible (see Parity).
- **House standards file.** The v13 coding pipeline stages
  `coding-agents/coding_agent/prompts/house_standards_v1.md` (dated September 2026). A comment in
  `coding_agent/config.py` calls it a byte-identical copy of `house_standards/House_Standards_v1.md`, but
  at the pinned commit the latter is a different, October 2026 revision. The adapter ships what the coding pipeline
  actually stages; worth raising upstream.
- **Dataset repo id.** Upstream's `scripts/download_dataset.py` defaults to `namkoong-lab/MBABench`,
  which does not resolve publicly; the dataset lives at `namkoong-lab/MBABench-2.0` (pass `--repo`).
- **Deviations from the upstream coding runner:**
  - Egress is enforced by Harbor's allowlist instead of the in-container iptables firewall; the image
    omits iptables, ipset and dnsutils and adds curl for Harbor's agent installers. Upstream allows
    only the running agent's vendor API; the template allows `api.anthropic.com` and `api.openai.com`
    for every agent.
  - Upstream runs the agent CLI as the unprivileged `agent` user (uid 1001); Harbor runs it as the
    container's default user.
  - Upstream records each API call through a trajectory relay; Harbor records trajectories itself.
    When a provider cuts a reply stream midway, Claude Code behind upstream's relay stops with
    `InvalidHTTPResponse`, which upstream records as an agent failure if no workbook was saved, and
    grades otherwise. Treat such attempts as infrastructure failures and re-run them (one per
    side could not be re-run and is left out of the parity numbers, see above).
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
  | `MBABENCH_GRADING=judge` without the model call (21 deterministic checks, answer check, CSV export) | 33.4 GB | 57 min |

  The answer check alone peaks at 26.5 GB, and the deterministic checks take 75 s. `adapter.py`
  (`VERIFIER_MEMORY_MB`) therefore gives task 99 `memory_mb = 49152` (~30% headroom); every other
  task keeps 8 GB. Task 101, the next-largest golden (26 MB), peaks at about 3 GB the same way (8 and
  14 min), so it needs no override. Task 99 can only be graded where a 48 GB container is allowed
  (not a 16 GB Docker Desktop). In both runs above the golden matched 200/200 answers.
- **Task 84's golden cannot be graded.** Its *Solution Model - Cashflows Sum* sheet has cells out to
  column XFD (16,384) over 53,549 rows. Upstream's answer check (`judge/utils/answer_check.py`,
  `_index_text_cells`, called from `extract_attempt`) walks every row and column of each delivered
  sheet with openpyxl, which creates a cell object for each of the ~877M positions. Grading the golden
  ran out of memory at 8 and 14 GB under Docker and at 128 GB on the Slurm node above (both grading
  modes, killed after ~20 min, growing ~6.5 GB/min). The answer check is left as upstream ships it,
  so task 84's oracle passes only through the hash short-circuit. An agent attempt is graded normally
  unless it also writes cells that far right; then the verifier fails without a reward. This should
  be reported upstream.
- **Size.** Each task carries its starting workbook twice (`environment/`, `tests/`) and its golden
  twice (`solution/`, `tests/`); the generated 101-task dataset is about 740 MB.

## Installation / Prerequisites

- Docker (or a cloud environment such as Daytona that supports network allowlists and separate
  verifier environments).
- Harbor CLI: `uv tool install harbor`.
- Python 3.12+ and `uv` for the adapter: `cd src/mbabench-2-0 && uv sync`.
- Network access to Hugging Face for task generation, and to GitHub and documentfoundation.org when the
  verifier image builds.
- API keys: the agent's provider key. `OPENAI_API_KEY` (optionally `OPENAI_BASE_URL`) only for
  `MBABENCH_GRADING=judge`. Oracle runs need neither.

## Troubleshooting

- **Verifier error with no reward:** the grading did not complete. `verifier/test-stdout.txt` holds
  `grade.py`'s log. In judge mode, check the judge key and endpoint (`OPENAI_API_KEY`,
  `OPENAI_BASE_URL`) and the grader label.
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
