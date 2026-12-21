# DataSpace → Harbor Adapter

## Overview

[DataSpace](https://github.com/HKUSTDial/DataSpace) evaluates data agents on
analytical questions over self-contained, task-local workspaces. Each workspace
mixes CSV, JSON, SQLite, Markdown, PDF, and video artifacts; questions and data
are in Chinese and English. The agent must find and combine the relevant
evidence and return the complete answer as a table. DataSpace is the official
benchmark of the [KDD Cup 2026 Data Agent Track](https://dataagent.top) and is
released under the MIT license.

The release has 410 tasks. All inputs are public, but gold results and frozen
evaluation configs are published for only **60 public-reference tasks**
(`metadata/public_reference_tasks.json`); the other 350 are withheld for
official evaluation. This adapter therefore generates **60 Harbor tasks**, one
per public-reference task, keeping the upstream task IDs (`task_10`, `task_18`, ...).
Of the 60 questions, 34 are in English and 26 in Chinese; 28 workspaces include
a video.

The agent prompt is the upstream native-harness prompt verbatim, the
environment reproduces the upstream Data Workbench Runtime, and scoring uses
the unmodified upstream evaluator. The adaptation also changes packaging,
paths, and the runtime constraints in Notes & Caveats. Claude Code's image
history and permission mode differ from upstream's harness; those differences
are listed there.

## What is DataSpace?

DataSpace ([paper](https://arxiv.org/abs/2608.03451),
[leaderboard](https://dataspace-bench.github.io/)) targets verifiable analytics
over heterogeneous data. Tasks cover evidence discovery, structured extraction,
joins across representations, filtering, aggregation, ranking, temporal
reasoning, and document or video understanding. The primary metric is **Task
Accuracy**: a task is correct only when the predicted table equals the gold
table under that task's frozen config. Header text and column order are not
scored; values are compared with per-column types (text, number, date,
datetime, Boolean), numeric precision and unit rules, and either ordered or
unordered (multiset) row semantics. The paper reports a best accuracy of
66.34% and a spread of up to 15.36 points across harnesses with a fixed
backbone.

## Adapter Features

- Pinned inputs: data from Hugging Face dataset `HKUSTDial/DataSpace` at
  revision `96be19257d7aa251dbce4771d46a26fc36f6dc52`, archive SHA-256
  `68f221fafcf0b50396eca55f8298af1ad73d586a6cac6995916afca535a560af`;
  code from `HKUSTDial/DataSpace@6491caa4c70cc06cacb6103ba73cefb00746abfe`.
- Automatic download, checksum verification, and extraction (or reuse of an
  existing extracted release via `--benchmark-root`).
- Instruction identical to upstream `relation_task_prompt` (prompt contract
  `relation-v2`) with the upstream native-harness paths: workspace
  `/mnt/workspace`, output `/mnt/output/prediction.csv`.
- Environment reproduces the upstream Data Workbench Runtime 1.0: same pinned
  base image digest, apt packages, pinned Python packages, `/opt/dataspace/TOOLS.md`,
  and single-threaded BLAS settings. Each task image contains only that task's
  workspace.
- Verifier runs the upstream `evaluation/evaluate.py` byte-for-byte with a
  config root containing only the current task; reward is 1 for a full table
  match and 0 otherwise. Grading uses Harbor's separate-verifier mode
  (`environment_mode = "separate"`): the agent image stays free of gold files,
  `prediction.csv` is passed as an artifact, and a light `tests/Dockerfile`
  runs the stdlib evaluator.
- Gold results and configs live only in `tests/` and `solution/`, which are not
  part of the agent image build context.

## Generated Task Structure

```
dataspace/
├── task_10/
│   ├── task.toml                     # name = "hkustdial/dataspace__task_10"
│   ├── instruction.md                # upstream prompt with question
│   ├── environment/
│   │   ├── Dockerfile                # Data Workbench Runtime 1.0
│   │   ├── TOOLS.md                  # upstream tool manifest
│   │   ├── capabilities.json
│   │   └── workspace/                # upstream input/task_10/context/
│   ├── solution/
│   │   ├── solve.sh                  # copies gold.csv to the prediction path
│   │   └── gold.csv
│   └── tests/
│       ├── Dockerfile                # separate verifier image (stdlib Python)
│       ├── test.sh                   # runs the evaluator, writes reward.txt
│       ├── evaluate.py               # upstream evaluator, unmodified
│       ├── configs/task_10.json      # frozen upstream config
│       └── gold/task_10/gold.csv
└── ...
```

Adapter code layout:

```
src/dataspace/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_dataspace.yaml              # oracle / general runs
├── run_dataspace_parity.yaml       # Harbor side of the parity experiment
├── generate_parity_sample.py       # regenerates parity_task_ids.txt
├── parity/harness_deepseek.yaml    # original side of the parity experiment
└── src/dataspace/
    ├── __init__.py
    ├── adapter.py
    ├── main.py
    ├── parity_task_ids.txt         # fixed 20-task parity subset
    └── task-template/
        ├── task.toml
        ├── instruction.md
        ├── environment/{Dockerfile,TOOLS.md,capabilities.json}
        ├── solution/solve.sh
        └── tests/{Dockerfile,test.sh,evaluate.py}
```

## Run Evaluation / Harness

### Running with Datasets Registry

After the dataset is published:

```bash
harbor run -d hkustdial/dataspace
harbor run -d hkustdial/dataspace -a <agent_name> -m "<model_name>"
```

Registry commands work only after the `harbor-datasets` PR is merged. Use the
local methods below until then.

### Using Job Configurations

`run_dataspace.yaml` runs the oracle by default; other agents are listed as
commented alternatives. Run from the directory that contains
`datasets/dataspace`:

```bash
harbor run -c src/dataspace/run_dataspace.yaml
harbor run -c src/dataspace/run_dataspace.yaml -a <agent_name> -m "<model_name>"

# Or point at the generated dataset directly
harbor run -p datasets/dataspace -a <agent_name> -m "<model_name>"
```

`run_dataspace.yaml` skips the verifier on `AgentTimeoutError`, so a file
left after a timeout is not scored. Harbor's own job mean then omits that
trial. The published parity numbers count it as 0 and keep a denominator of
20; see Parity below. The direct `-p` and `harbor trial` commands do not load
that file, so a real-agent run via those commands needs the same
`override_error_policy`.

### Running Individual Trial

```bash
harbor trial start -p datasets/dataspace/task_10
harbor trial start -p datasets/dataspace/task_10 -a <agent_name> -m "<model_name>"
```

## Usage: Create Task Directories

```bash
cd src/dataspace
uv run dataspace --output-dir ../../datasets/dataspace
```

Available flags:

- `--output-dir`: directory to write generated tasks (default `datasets/dataspace`).
- `--limit`: generate only the first N tasks (by numeric task ID).
- `--overwrite`: replace existing task directories.
- `--task-ids`: generate only these tasks (`task_10` or `10`).
- `--benchmark-root`: use an already extracted `DataSpace-Benchmark/` directory.
- `--cache-dir`: download and extraction cache (default
  `~/.cache/harbor-dataspace`, or `$DATASPACE_CACHE_DIR`).
- `--split`: `full` (default, all 60 tasks) or `parity` (the fixed 20-task
  parity subset in `src/dataspace/parity_task_ids.txt`).

The parity subset is regenerated deterministically with
`uv run python generate_parity_sample.py --benchmark-root <path>`: strata are
(has video, question language), allocation is proportional with
largest-remainder rounding, and the seed is 42.

The first run downloads a 2.9 GB archive (15 GB extracted, of which the 60
public-reference workspaces are 2.2 GB).

## Comparison with Original Benchmark (Parity)

Parity is Scenario 1: the original benchmark already runs Claude Code. Both
sides ran Claude Code 2.1.217 with `deepseek-v4.1-flash` (served by the 2077AI
gateway from snapshot `deepseek-v4-1-flash-261017`) on the 20-task parity
subset, three runs per side, 1,800 s per task, local Docker. Each original run
executed at the same time as the matching Harbor run (concurrency 2 per side),
so both sides saw the same gateway conditions. Scores are `task_accuracy` on a
0–1 scale (passed tasks / 20), reported as mean ± sample SEM.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|------------------|--------------|------------------------------|----------------------------|
| claude-code@2.1.217 | deepseek-v4.1-flash | task_accuracy | 3 | 20 (33.3%) | 0.4833 ± 0.0726 | 0.4333 ± 0.0833 |

Raw runs: original [0.50, 0.60, 0.35]; Harbor [0.60, 0.35, 0.35]. The run
ranges are identical ([0.35, 0.60]). See [`parity_experiment.json`](parity_experiment.json).

Supporting checks on the same runs:

- Timeouts were symmetric: 15 original and 13 Harbor trials hit the 1,800 s
  limit. Within each pair, per-turn model latency matched (for example
  48.0 s vs 51.9 s on video tasks and 8.3 s vs 9.4 s on text tasks in pair 3).
- Tool use was nearly identical (Bash 1,687 vs 1,687 calls, Read 443 vs 447,
  Write 6 vs 5); Harbor's agent called no tool outside upstream's allowlist.
- Per-task disagreements go both ways (for example `task_103` favored Harbor,
  `task_329` and `task_361` favored the original side) and fail the same way
  on both sides (`column_count_mismatch` or a timeout), consistent with
  sampling noise.
- Published Harbor scores count every `AgentTimeoutError` as 0 and divide by
  all 20 tasks. On the saved runs that is 12/20, 7/20, and 7/20 (0.60 / 0.35 /
  0.35). Three timed-out trials had left a correct file, so the raw Harbor
  rewards were 0.65 / 0.40 / 0.40. These runs used the template from before
  the non-root user and `no-network` settings, and their command logs contain
  no network downloads.
  `run_dataspace.yaml` and `run_dataspace_parity.yaml` both set
  `override_error_policy` so Harbor skips the verifier on `AgentTimeoutError`.
  That stops a late file from scoring 1. Harbor's own job mean then drops the
  timed-out trials instead of counting them as 0; for these timeout counts
  that mean would be 12/19, 7/14, and 7/14. The published numbers keep the
  denominator of 20.

A first round run without these controls showed original 0.500 ± 0.087 vs
Harbor 0.417 ± 0.044 (ranges overlapped) but with three video tasks timing
out in every Harbor run. Diagnosis found two causes, both fixed for the
reported round: upstream's Anthropic relay kept only the 5 most recent images
per request while Harbor's stock agent sends the full history, and the runs
were sequential across one night in which gateway latency rose from about
6 s to 10 s per turn, with two of three Harbor runs in the slow late window.
Command execution was 2–8% of agent time on both sides, so the 2 CPU / 8 GB
task limits were not a factor.

Oracle verification: 60/60 tasks reach reward 1.0 with the oracle agent, and
the nop agent scores 0.0 (`missing_prediction`), confirming the verifier does
not pass without a prediction.

**Original side.** Use
[dongdong3272/DataSpace@622588ab899c1364dc17f5dc5757b4f677c88b1f](https://github.com/dongdong3272/DataSpace/tree/622588ab899c1364dc17f5dc5757b4f677c88b1f)
(`harbor-parity` at that commit): upstream `6491caa` plus two opt-in settings
whose defaults keep upstream behavior. `experiment.model.accepted_response_models`
lets the Claude Code single-backbone audit accept the gateway's snapshot name
(any other model is still rejected), and
`harnesses.claude-code.max_images_per_request` (default 5) is set to 600 so
the original side sends the same requests as Harbor's stock agent. The config
is [`parity/harness_deepseek.yaml`](parity/harness_deepseek.yaml).

```bash
git clone https://github.com/dongdong3272/DataSpace && cd DataSpace
git checkout 622588ab899c1364dc17f5dc5757b4f677c88b1f
cd baseline
python3 -m venv .venv && .venv/bin/pip install -e .
./scripts/build_harness_images.sh && ./scripts/install_harness_runtimes.sh
cp /path/to/adapters/src/dataspace/parity/harness_deepseek.yaml configs/
export PPAPI_API_KEY=...   # 2077AI parity gateway key
# input root and config root containing only the 20 parity tasks
.venv/bin/dataspace-baselines batch --harness claude-code \
  --input-root /path/to/parity-input --config configs/harness_deepseek.yaml \
  --run-root runs/claude-code/run_1 --concurrency 2
python3 ../evaluation/evaluate.py --prediction-root runs/claude-code/run_1/predictions \
  --gold-root /path/to/DataSpace-Benchmark/output --config-root /path/to/parity-configs
```

**Harbor side.**

```bash
cd src/dataspace
uv run dataspace --split parity --output-dir ../../datasets/dataspace-parity
cd ../..
export ANTHROPIC_API_KEY=...   # 2077AI parity gateway key
export ANTHROPIC_BASE_URL=https://app.ppapi.ai
harbor run -c src/dataspace/run_dataspace_parity.yaml --job-name dataspace-parity-claude-1
```

Start the original and Harbor commands for the same run index at the same
time. `run_dataspace_parity.yaml` pins Claude Code 2.1.217, disables
WebSearch and WebFetch, sets the same Claude Code context/output/auto-compact
environment the upstream harness injects, skips grading on agent timeout (see
above), and raises the agent setup timeout (installing Claude Code takes about
270 s alone and exceeds the 360 s default when several trials install at
once). The agent time limit is unchanged.

## Notes & Caveats

- Only the 60 public-reference tasks are adapted; the 350 withheld tasks have
  no public gold or config.
- Upstream runs native CLIs inside a Bubblewrap jail with a read-only
  workspace bind and no network for generated commands. In Harbor the agent
  runs inside the task container as the non-root user `agent`
  (`[agent].user`). The workspace is root-owned and mode `a-w`, so that user
  cannot make it writable. `/mnt/output` is owned by `agent`. Gold tables for
  these 60 tasks are public, so `[agent].network_mode` is `no-network` and
  generated commands cannot download them. Harbor still allows the agent's
  inference host while the agent runs. A run-specific `--allow-agent-host`
  replaces that automatic host. The grading copy of the gold stays in the
  separate verifier image, and the agent output is transferred as a sanitized
  artifact. On Harbor 0.27, an agent-phase network that is not `public` also
  disables the agent's own web search and fetch tools, including when the
  task is started with `harbor run -p` rather than the parity job config.
  That automatic disable is skipped only if the caller explicitly sets
  `disable_web_search`.
- The upstream prompt and runtime name the task and the tools path. The
  instruction keeps `Task ID` and `/opt/dataspace/TOOLS.md`, and `TOOLS.md`
  keeps the phrase "benchmark workspace". Those strings are shared with
  upstream, so the agent can see the benchmark name. They are left unchanged
  so the prompt stays verbatim. Gold for these 60 tasks is public, which is
  why the agent network stays `no-network`.
- Upstream's Claude Code relay keeps only the 5 most recent images in each
  request and replaces older images with a placeholder. Harbor's stock
  `claude-code` agent sends the full history, and it has no setting for that
  cap. Parity raises the original side to `max_images_per_request: 600`
  (DeepSeek's limit) so both sides send the same history. The paper and
  leaderboard do not record the cap used for their Claude Code numbers, so a
  comparison with those numbers is a comparison against upstream's default of
  5.
- Upstream starts Claude Code with `--permission-mode dontAsk` and allows
  only `Bash`, `Read`, `Write`, `Edit`, `Glob`, and `Grep`. Harbor's agent
  defaults to `bypassPermissions`. The parity runs called no tool outside
  that list. The reference job configs leave Harbor's permission mode as it
  is.
- Upstream accepts a prediction only when the harness exits cleanly; a file
  left after a timeout counts as missing. Harbor's own default still runs the
  verifier after an agent timeout, so a prediction written before the timeout
  would be scored. `run_dataspace.yaml` and `run_dataspace_parity.yaml` both
  set `override_error_policy: {AgentTimeoutError: {should_grade: false}}`,
  so the verifier does not run and Harbor's job mean omits that trial. The
  published parity scores count each `AgentTimeoutError` as 0 and divide by
  20. A command that does not load either file still needs that override.
- `test.sh` still rejects a symlinked `prediction.csv` as defense in depth;
  Harbor's separate-verifier artifact upload already strips unsafe symlinks.
- Several public tasks share identical gold tables (for example, three tasks
  have 12,962-row answers); this is upstream data, not an adapter artifact.
- The pinned upstream evaluator can crash on a prediction such as `1e100` in
  a column compared to a fixed number of decimal places. The value passes the
  plain-number and finiteness checks, then `Decimal.quantize` raises
  `InvalidOperation` at precision 100. `evaluate.py` does not catch that
  exception, so `test.sh` exits before writing `reward.txt` and Harbor
  records a verifier failure rather than a score of 0. The upstream
  evaluator fails the same way. The file stays unmodified. The reported
  parity runs did not hit this input.

## Installation / Prerequisites

- Docker installed and running.
- Harbor CLI (`uv tool install harbor`); verified with Harbor 0.27.0.
- Python 3.12+ and `uv`:
  ```bash
  cd src/dataspace
  uv sync
  ```
- About 20 GB of free disk for the archive, extraction, and generated tasks,
  plus Docker images (the shared base layers are built once; each task adds its
  own workspace layer).
- Agent API keys exported as environment variables for non-oracle runs.

## Troubleshooting

- `... is not an extracted DataSpace release`: `--benchmark-root` must point at
  the `DataSpace-Benchmark/` directory that contains `input/`, `output/`,
  `evaluation/`, and `metadata/`.
- `SHA-256 mismatch`: delete the cached archive under `--cache-dir` and rerun.
- The first image build installs ffmpeg and Tesseract and takes a few minutes;
  later tasks reuse the cached layers.

## Citation

```bibtex
@article{li2026dataspace,
  title        = {DataSpace: Benchmarking Data Agents for Verifiable Analytics
                  over Heterogeneous Workspaces},
  author       = {Boyan Li and Zhuowen Liang and Yupeng Xie and Xiaotian Lin and
                  Tianqi Luo and Xinyu Liu and Yizhang Zhu and Zhangyang Peng and
                  Yuan Li and Zhengxuan Zhang and Jiayi Zhang and Nan Tang and
                  Guoliang Li and Yuyu Luo},
  journal      = {arXiv preprint arXiv:2608.03451},
  year         = {2026},
  url          = {https://arxiv.org/abs/2608.03451}
}
```

## Authors & Contributions

This adapter is developed and maintained by
[Houdong Liang](mailto:houdongliang84@gmail.com).

**Issues and Contributions:**

- Submit issues and pull requests to [harbor-index/adapters](https://github.com/harbor-index/adapters).
- Follow the repository contribution and coding-style guidelines.

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
