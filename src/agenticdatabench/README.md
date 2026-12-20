# AgenticDataBench → Harbor Adapter

## Overview

AgenticDataBench tests data agents on real-world data-science work. Each task puts the agent in a folder of real data files (CSV, JSON, shapefiles and others) with a business question that takes several steps of loading, cleaning, joining, statistics, modelling or plotting. The agent saves output files, and the grader compares them with gold files.

- **Source:** 246 public tasks (`testbed/tasks/dev.jsonl`) in 15 domains: agriculture, ecommerce, energy, entertainment, financial, healthcare, loan_model, loan_risk, marketing, real_estate, social_network, sports, strategy, tourism and transportation. Upstream also holds 98 private tasks, which are not available.
- **This adapter:** 230 tasks in 14 domains. 16 are excluded because no honest answer can score 1.0 on them (see [Notes & Caveats](#notes--caveats)): 9 are graded at least partly on metrics the agent reports about itself, 6 on a model metric (AUC or KS) recomputed from the agent's predictions, where full marks need a perfect model, and 1 (loan_risk_1) asks for a different file and columns than its grader reads. All 9 public marketing tasks are among the 16, so marketing has no tasks here.
- **Outputs graded:** 189 tasks write CSV files, 40 PNG charts, 41 JSON, 9 text files and 3 SQLite databases (a task can write several kinds). There are 320 checks across the 230 tasks, 1 to 5 per task.
- **Sources:** tasks, gold files and grader from GitHub `AgenticDataBench/AgenticDataBench` at `7587cd6` (v1.2.1, 2026-12-16); input data from Hugging Face `shawnzzzh/AgenticDataBench` at `3b0ac3f`. Both are Apache-2.0.
- **Prompt changes for agents:** none. The instruction is upstream's own prompt for its Claude Code and Codex runners, with the work folder at `/workspace`, as upstream uses.

## What is AgenticDataBench?

AgenticDataBench ([paper](https://arxiv.org/abs/2607.01647), VLDB 2026; [code](https://github.com/AgenticDataBench/AgenticDataBench)) is a benchmark from Tsinghua University and Ant Group for LLM data agents. Tasks are written around reusable data-science skills (each task lists the skills it exercises) and mix curated real-world analysis requests with generated ones. Upstream runs four agents (its own DA-Agent, smolagents, Claude Code and Codex) in a Docker container whose work dir holds the task's domain data, then grades the saved files with deterministic checks: `compare_csv` (numeric tolerance, row order optional), `compare_json`, `compare_image` (plot data and figure properties), `compare_text`, `compare_sqlite` and `compare_model` (prediction quality against gold labels). A task's score is the mean of its checks, so partial credit is possible. No LLM judge is involved.

## Adapter Features

- **Pinned sources.** Tasks, gold files and grader at GitHub commit `7587cd6` (v1.2.1); data at Hugging Face revision `3b0ac3f`.
- **Same environment as upstream's runners.** `python:3.10-bullseye` (pinned by digest), the same system packages and the same Python packages. Upstream installs those unpinned, so they are pinned here to the versions current on 2026-10-13 (when the adapter was first pinned, at `e81dda8`; upstream has since added only `scipy` to the grader's list, which was already pinned). The work dir is `/workspace` and holds the contents of the task's domain folder, as upstream copies it.
- **Data checked on download.** The image build fetches the domain folder file by file from the pinned revision and checks each file's size and hash (sha256 for LFS files, the git blob hash otherwise). The fetch step is identical for every task of a domain, so Docker's layer cache keeps one copy per domain.
- **Chart tasks get upstream's plot helper.** As in upstream, tasks graded by `compare_image` get `image.py` in the work dir, and the instruction asks the agent to call `Plotprocess.plot_process` before saving the figure. This writes the plot data the grader compares. Upstream's runners take the chart names from each task's `post_process_func`; the adapter takes them from the `compare_image` checks, which gives the same names for all 40 chart tasks.
- **Upstream's grader.** `tests/evaluate.py` runs each task's own `eval_func` strings with upstream's metric functions (vendored in `tests/metrics/` from `7587cd6`). It binds file paths and averages scores exactly as upstream's `Evaluator` does, within the same 120 s evaluation timeout: a check that raises scores 0 and the task's other checks still run, and a score that is not a finite number counts as 0. The metric functions are upstream's, with two changes: the agent's chart `.npy` is loaded without running code from it, and a chart check grades the chart file the task asks for (see [Notes & Caveats](#notes--caveats)).
- **Grading in a separate container.** As upstream grades outside the agent's container, the verifier here runs in a fresh container from the same image (`[verifier] environment_mode = "separate"`). It receives only the files listed in `task.toml`'s `artifacts`: the outputs the task asks for, plus the plot data next to each graded chart. The gold files never enter the agent's container, and nothing the agent changes there (the grader's packages, Python itself) reaches the grader. Its output files do reach the grader, so the plot data (`.npy`) is loaded with only numpy arrays, dtypes and scalars allowed; upstream's `np.load(..., allow_pickle=True)` would run code from a crafted file (see Notes & Caveats). Check: a solve.sh that does no work but replaces the grader's Python with a script that writes reward 1.0 scored 1.0 with the grader in the agent's container, and 0.0 with it in its own container (financial_52, Harbor 0.27.0).
- **Oracle.** `solution/solve.sh` copies upstream's gold files into `/workspace` under the output names the task asks for: for each output, the gold file its check compares it with (the first one when a check accepts several variants of the answer), plus the plot data for chart tasks.
  - Harbor oracle (Harbor 0.27.0, Docker, 2 trials at a time, all 230 tasks generated at upstream `7587cd6`, finished 2026-12-20): 230/230 score 1.0 in one pass, 0 errors, 2 h 13 min.
  - Offline check (2026-12-20, no Docker): each generated task's own `tests/evaluate.py`, run with the verifier's pinned packages on just the oracle files its `task.toml` artifacts name, scores 1.0 on all 230 tasks; with an empty `/workspace` it scores 0.0 on all 230.

## Generated Task Structure

```
agenticdatabench/
├── agriculture_14/
│   ├── task.toml                 # Separate verifier and its artifacts; 2 CPUs; memory and storage sized from the domain data; 3600 s agent / 600 s verifier timeouts
│   ├── instruction.md            # Upstream's Claude Code / Codex prompt, with the plotting block for chart tasks (and the output name on 11 tasks)
│   ├── environment/
│   │   ├── Dockerfile            # python:3.10-bullseye with upstream's packages and the domain data in /workspace
│   │   ├── fetch_data.py         # Downloads and checks the domain's files from the pinned HF revision
│   │   ├── data_manifest.tsv     # The domain's files: path, size, hash
│   │   ├── image.py              # Upstream's plot helper (chart tasks only)
│   │   ├── requirements-agent.txt
│   │   └── requirements-verifier.txt
│   ├── solution/
│   │   ├── solve.sh              # Copies the gold files to /workspace under the output names
│   │   └── output/               # Those files (and output.json / output.npy plot data for charts)
│   └── tests/
│       ├── test.sh               # Runs evaluate.py in the verifier venv (in its own container)
│       ├── evaluate.py           # Upstream's scoring loop for one task
│       ├── task_config.json      # The task's eval_func, output and gold file names
│       ├── gold/                 # Upstream's gold files, with any accepted variants of the answer
│       ├── metrics/              # Upstream's metric functions (SOURCE.md lists the two changes)
│       └── da_utils.py           # Upstream's timeout helper
```

Adapter code layout:

```
src/agenticdatabench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_agenticdatabench.yaml
├── src/agenticdatabench/
│   ├── adapter.py                # Task generation
│   ├── main.py                   # CLI
│   ├── excluded_tasks.json       # The 16 excluded tasks and why
│   └── task-template/
└── tests/
    ├── test_adapter.py           # Generation tests (no network)
    ├── test_evaluate.py          # evaluate.py: paths, mean, missing output, crashing check, timeout, no reward
    ├── test_grader_chart.py      # compare_image grades the chart file the task asks for
    ├── test_grader_json.py       # compare_json_normalized scores NaN and infinity 0
    ├── test_grader_model.py      # compare_model scores a failed metric 0
    ├── test_grader_npy.py        # The grader refuses code in an agent-written .npy
    └── test_grader_table.py      # compare_csv matches an infinity only with the same infinity
```

## Run Evaluation / Harness

Until the dataset is published to the Harbor registry, generate the tasks locally (see [Usage](#usage-create-task-directories)) and run them from the repository root.

```bash
# Oracle on the full dataset (default job config)
harbor run -c src/agenticdatabench/run_agenticdatabench.yaml

# Any Harbor agent on a locally generated dataset
harbor run -p datasets/agenticdatabench -a claude-code -m claude-haiku-4-5

# One task
harbor run -p datasets/agenticdatabench -i agriculture_14 -a claude-code -m claude-haiku-4-5

# Resume a job
harbor job resume -p /path/to/jobs/directory
```

Results go to `jobs/` by default.

## Usage: Create Task Directories

```bash
cd src/agenticdatabench
uv run agenticdatabench --output-dir ../../datasets/agenticdatabench
```

Available flags:
- `--output-dir`: directory to write generated tasks
- `--task-ids`: only these tasks (upstream ids, e.g. `agriculture_14`). An id that would not be generated (unknown, excluded, or outside `--split parity`) is an error.
- `--limit`: only the first N tasks
- `--overwrite`: overwrite existing tasks
- `--source-dir`: a local checkout of the AgenticDataBench GitHub repo at the pinned commit, instead of fetching it. Generation stops if its `HEAD` is not `7587cd6` or its `testbed/tasks` or `testbed/gold` has local changes.
- `--include-excluded`: also generate the 16 excluded tasks (for checking the exclusions). Outputs that are graded only against labels or self-reported numbers have no gold answer, so their oracle leaves those files out.
- `--split parity`: only the 50-task parity subset (see Parity)

Generation needs network access to GitHub (the repo at the pinned commit) and to the Hugging Face API (the file list of the pinned revision). The generated tasks take about 490 MB, mostly gold files. The images share about 4.6 GB of base layers (Python, system and data-science packages, the verifier venv) and add the task's domain data: under 0.6 GB for 10 of the 14 domains, 1.0 GB for entertainment, 1.3 GB for transportation, 3.1 GB for ecommerce, and up to 1.8 GB for a single loan_risk task. All 230 tasks together use 17.3 GB of input data.

## Comparison with Original Benchmark (Parity)

TODO: parity has not been run yet. The plan below was approved on the adapter PR on 2026-12-07. The adapter has since moved from upstream `e81dda8` to `078b4f4` (the subset was redrawn by the same procedure, see Subset) and to `7587cd6` (v1.2.1, grader fixes only; tasks and gold files unchanged), and the model from `claude-haiku-4-5` to `deepseek-v4.1-flash`, which the parity API's sponsor prefers (see Model ID).
- **Scenario 1.** Upstream already runs Claude Code (`testbed/run.py --agent claude-code`).
- **Original side:** upstream's own harness and grader from the fork at [`75ec235`](https://github.com/Pranavv-dev/AgenticDataBench/tree/75ec2356c91d34fa40cd39b864e70c7018269efd) (branch `harbor-adapter-7587cd6`): upstream at `7587cd6` with the `.npy` loading and chart-check changes and the two harness fixes described below. Its runner starts Claude Code exactly as Harbor 0.27.0's `claude-code` agent does: in this adapter's task image (same base image digest, system and Python packages) with Claude Code 2.1.311 installed by Harbor's own install commands, as root, with the prompt piped on stdin, logs and `CLAUDE_CONFIG_DIR` under `/logs/agent`, and the same environment variables. Credentials come from the environment, as on Harbor. Upstream ran `claude -p` as a non-root user, installed everything unpinned and hard-codes DashScope's endpoint. `testbed/harbor_parity/test_identical_launch.py` on the fork checks the launch against Harbor's own `ClaudeCode` class. On one task run against a stand-in model API (no model calls), both sides sent identical requests: every header and body field, including the system prompt and tools, apart from per-run ids.
- **Harbor side:** `claude-code@2.1.311` with `deepseek-v4.1-flash` on the parity subset, Harbor 0.27.0 from PyPI.
- **The same on both sides:** upstream's prompt with the plotting block for chart tasks, and the output-name sentence on the 11 tasks that need it (see Notes & Caveats; the fork's runner adds it the same way, and its prompt equals `instruction.md` byte for byte for all 230 tasks), the Claude Code launch and requests above, the 3600 s agent timeout, and upstream's grader with the same pinned packages.
- **CPU and memory:** the fork's runner starts each container with the limits Harbor gives that task (2 CPUs; 4, 8 or 16 GB, from `harbor_parity/task_resources.json`, which equals the generated `task.toml` files; checked by `harbor_parity/test_resource_limits.py`). Upstream's runner sets none.
- **Kept from upstream's harness on the original side:** the work dir is a host folder mounted into the container, so file timestamps and Python's unsorted directory listing order differ from Harbor's. Shell `ls` output is the same.
- **Subset:** 50 of the 230 tasks (`--split parity`), spread over the domains in proportion to their size with at least one each, drawn with seed 0 before any run, from the 231 tasks kept at the time. loan_risk_1, excluded afterwards, wasn't drawn, and the adapter keeps it in the draw's pool (`PARITY_DRAW_ALSO`) so the subset stays the same. It covers all 14 domains and every check type. By the tasks that have each kind of check: 39 of the 177 with a CSV check, 8 of 40 with a chart, 7 of 41 JSON, 4 of 15 model, 3 of 9 text and 1 of 3 SQLite. The 50 ids are in the fork's `harbor_parity/parity_tasks.txt`. The same procedure over the 229 tasks at `e81dda8` gave 44 of these 50; the move swapped loan_model_18, loan_risk_3, 6, 8 and real_estate_21, 25 for loan_model_14, loan_risk_7, 9, 31 and real_estate_19, 22.
- **Order:** a 5-task pilot on both sides (done at `e81dda8` with `claude-haiku-4-5`, to estimate cost; all 5 tasks are still in the subset), the same 5 tasks again on both sides at the current adapter and fork heads with `deepseek-v4.1-flash` (to catch a launch or grading break, and to measure cost, before the full runs), then one full run per side, then the other two per side, alternating sides so that a change on the model API's side can't land on one side only. Nothing in the adapter, the fork or the grader changes once the full runs start.
- **Model API outages:** a trial whose agent stopped on a model API outage is not a low score, so it is rerun, the same way on both sides. Harbor's `claude-code` agent classifies a non-zero exit from Claude Code's error and failed-result events (`ClaudeCode._classify_exec_error`, Harbor 0.27.0), and the trial's `exception_info` records the result. On the original side the fork's runner records such an exit as `Agent exited with code N`, and the fork's `harbor_parity/api_errors.py` runs Harbor's own method on Claude Code's output (saved to the task's `dabench/agent_output.txt`) with the fork's launch command; it lists the trials to rerun on either side. Only outages are rerun: `ApiRateLimitError`, `ApiUsageLimitError`, `ApiOverloadedError`, `ApiInternalServerError`, `ApiConnectionClosedError` and `ApiResponseStalledError`. A context-window overflow, an output-token limit, a safety refusal or an unknown API error is the trial's own result. Each affected trial is rerun on its own side (up to 2 more times) and the first attempt without an API error counts; neither `run.py --retry_failed` nor Harbor's `--max-retries` is used, since both retry other failures too. Each run reports how many trials were rerun and why.
- **Runs and metric:** 3 runs per side. A run's score is the mean task score (0–1) over the 50 tasks; reported as mean ± sample SEM. Upstream's `evaluate.py` averages over the tasks that have a result, so each original-side run is checked to have all 50, and each Harbor-side run to have a reward for all 50 trials (no verifier errors). The sides match if their ranges overlap.

```bash
# Harbor side
uv run agenticdatabench --split parity --output-dir ../../datasets/agenticdatabench-parity
harbor run -p ../../datasets/agenticdatabench-parity -a claude-code -m deepseek-v4.1-flash --ak version=2.1.311 -n 2

# Original side (fork at 75ec235, branch harbor-adapter-7587cd6), from testbed/, with the same
# ANTHROPIC_API_KEY / ANTHROPIC_BASE_URL in the environment as the Harbor side
docker build -t claude-code da_agent/images/claude-code
# Grade with the verifier's pinned packages (Python 3.10, as in the task image):
python3.10 -m venv .venv-grader
.venv-grader/bin/pip install -r <adapters repo>/src/agenticdatabench/src/agenticdatabench/task-template/environment/requirements-verifier.txt
# One run. Give each run its own --suffix and --output_dir: run.py reuses an existing experiment
# with the same suffix and skips the tasks it has already finished.
python run.py --agent claude-code --model deepseek-v4.1-flash --suffix parity-r1 --output_dir output/parity-r1 \
  --example_names "$(paste -sd, harbor_parity/parity_tasks.txt)" \
  --resource_limits harbor_parity/task_resources.json
.venv-grader/bin/python evaluate.py --output_dir output/parity-r1/claude-code-parity-r1-<id> --result_dir results/parity-r1
# evaluate.py averages over the tasks that have a result: check that it prints "Number of results: 50".
```

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.311 | deepseek-v4.1-flash | Mean task score (0–1) | 3 | 50 of 230 (21.7%) | TODO | TODO |

Links: [original benchmark](https://github.com/AgenticDataBench/AgenticDataBench), [fork used for the original side](https://github.com/Pranavv-dev/AgenticDataBench/tree/75ec2356c91d34fa40cd39b864e70c7018269efd), [adapter PR](https://github.com/harbor-index/adapters/pull/53). The dataset PR and the parity upload are TODO.

## Notes & Caveats

**Excluded tasks (16).** Each task and its reason is in `excluded_tasks.json`. A task is left out only when no honest answer can score 1.0 on it, as Harbor's adapter guide asks.
- **Model metric from predictions, where 1.0 needs a perfect model** (loan_model_2, 3, 5, 8; marketing_13; loan_risk_15). `compare_predictions` recomputes the test AUC or KS from the agent's per-row scores and hidden labels, and maps it linearly from [0.5, 1.0] (AUC) or [0.1, 1.0] (KS), so full marks need an AUC or KS of 1.0. Upstream's own models report test AUCs of 0.59–0.63 on the loan_model tasks (0.17–0.27 on those checks), and its reference predictions for loan_risk_15 have a KS of 0.186 (score 0.096). For loan_model_2, 3, 5, 8 and marketing_13 the test labels are in the agent's own data files, so scores equal to the labels reach 1.0: short of a perfect model, only an answer that copies the labels can pass.
- **Self-reported metrics** (loan_model_9; marketing_2, 3, 4, 5, 6, 9, 12, 14). `compare_json_normalized` maps numbers the agent writes into `output.json` onto [0, 1] by range, such as `"AUC": [0.5, 1.0]`, with no labels or predictions behind them. On loan_model_9 and marketing_6, 12, 14 every graded number is self-reported, so a fabricated `output.json` scores 1.0, while upstream's own answer scores 0.549 (loan_model_9) or 0 (the marketing gold files are empty). On marketing_2, 3, 4, 5, 9 the CVR values are now checked against the gold file (within 0.02), but the AUC values are not: the right CVRs with a made-up AUC of 1.0 score 1.0, with an AUC of 0.75 they score 0.75, and upstream's gold file, which has no AUC, scores 0.5.
- **Instruction contradicts the grader** (loan_risk_1). The instruction asks for one file, `output.csv`, with exactly the columns scene_code, month, auc and ks, computed from a `score` column. The data has no `score` column; it has four score columns (cro_general, cro_general_reg, cro_general_mle, cro_sceneid). The grader reads `output_1.csv` and `output_2.csv`, keyed on a `monitor_col` column the instruction never mentions, with results for all four score columns. Graded with the task's own grader, an answer that follows the instruction scores 0 even with the gold's own numbers, and so does one that uses the grader's file names but the instructed columns. The oracle passed only because it writes the gold's files. Upstream's task has the same mismatch.

**Output names added to 11 prompts.** Upstream's checks read each output by file name, but 11 tasks never say which name: healthcare_11, 14, 15, 16, 17, 18, 19, 20, social_network_24 and sports_11 grade `output.csv`, and healthcare_12 grades `output.db` with table `unified_patient_data`; the question names neither. An agent that names its own file scores 0 however good its answer: `claude-code` with `claude-opus-5-5` (Harbor 0.27.0, one trial each, 2026-12-20) scored 0 on all 11, saving for example `patient_risk_profile.db` and `unified_athlete_physique.csv`, and so did `claude-haiku-4-5` on healthcare_12 in the pilot. The data, gold files and checks are fine, so instead of excluding them the adapter adds one sentence after upstream's prompt, only where the question doesn't name a graded output: "Save the result as output.csv." (for healthcare_12: "Save the result as output.db (table unified_patient_data)."). The names come from each task's own checks (`output_name_note` in `adapter.py`), and the other 219 prompts are unchanged. As Harbor's adapter guide asks for prompt changes, the fork's runner adds the same sentence, so both sides of parity send the same prompt (healthcare_12 is in the parity subset). With the sentence, the same run (one trial each, 2026-12-20) found and graded every output on its content: social_network_24 scored 1.0, sports_11 0.29 and healthcare_14 0.08, and the other 8 failed on the answer itself (row counts, values), never on a missing file. Reported upstream: [AgenticDataBench#3](https://github.com/AgenticDataBench/AgenticDataBench/issues/3).

Three tasks excluded at `e81dda8` are back, because upstream (since `078b4f4`) grades them against gold answers: real_estate_17 (`pearson`, which the grader now implements, on rows paired by state and year) and loan_model_13 and 14 (`compare_json` against the gold file; loan_model_14 accepts any of four gold variants). Their gold files score 1.0, and made-up answers that read no data score far lower: 0 on 200 random real_estate_17 answers built from the gold's own states and years, 0 for `{"best_test_auc": 1.0}` and 0.125 for plausible values from the wrong run on loan_model_13, and 0.06–0.19 for guessed answers on loan_model_14.

**Grader.** `078b4f4` fixes, in upstream's own code, the grader bugs that this adapter and the fork used to patch: an empty gold list or dict scored 0 (12b3237), `compare_json` with no thresholds compared nothing (1c647f2), chart subplots with no gold data never matched (2343168), and a `compare_model` metric that failed scored 1.0 for lower-is-better metrics, as did every multi-column check (fde3705). v1.2.1 (`aec7134`) fixes three more: an infinity in a CSV cell matched any gold number (below), NaN or an infinity in a JSON range field scored 1.0, and a check that raised ended the grading of the task's other checks, so the task's mean was taken over fewer checks. The vendored metrics and `tests/evaluate.py` follow upstream at `7587cd6`; `tests/metrics/SOURCE.md` lists the two changes, the `.npy` loading and the chart check below. `tests/test_grader_model.py` checks that a failed `compare_model` metric scores 0, `tests/test_grader_json.py` that a non-finite JSON value scores 0, and `tests/test_evaluate.py` that one failing check leaves the others graded.

**CSV checks that ignore row order accept padded output.** With `ignore_order=True`, upstream's `compare_csv` matches each gold column against values anywhere in the output and allows extra rows. So a file holding a dense grid of numbers under the expected name passes some checks without reading any data: a single column from −1000 to 1000 in steps of 0.01 plus a 1%-spaced log grid (207,711 rows), saved under every CSV output name and graded by each generated task's own grader (outside Docker, with the verifier's packages), scored 1.0 on 11 of the 211 CSV checks of the 231 tasks kept at the time (before loan_risk_1 was excluded) and gave 5 tasks reward 1.0 (agriculture_12, ecommerce_14, ecommerce_15, financial_425, transportation_24; the middle three are in the parity subset). This is how upstream grades, and capping the rows would change scores for honest answers that include extra rows, so the check is left as upstream has it. An agent would have to set out to game the check, and a reviewer can spot such a file in the trial's artifacts.

**An infinity in a CSV cell matched any gold number** (fixed upstream in v1.2.1). In upstream's row-matched `compare_csv` comparison (checks with `key_columns`, 179 of the 209 CSV checks), a cell was accepted when |a − b| ≤ tol · max(|a|, |b|). With an infinity on either side both sides are inf, so `inf` or `-inf` matched every gold number. 173 of the 231 tasks had an oracle CSV with a numeric column that is not a key; with `inf` written into every such column, each task's own grader gave reward 1.0 on 102 of them (19 in the parity subset). pandas gives `inf` for an honest division by zero. Reported upstream ([AgenticDataBench#2](https://github.com/AgenticDataBench/AgenticDataBench/issues/2)) and fixed in `aec7134`: only finite numbers are compared with the tolerance, and an infinity matches only the same infinity. The adapter and the fork use upstream's fix. `tests/test_grader_table.py` covers it.

**Some kept checks are easy to pass.** These are upstream's checks, graded as upstream grades them. On social_network_27 (in the parity subset) the expected answer is a single loss of 0.0, so an output of 0 scores 1.0 without running the optimizer. On healthcare_08, `compare_model` keeps its default bounds, so each metric's MAE is mapped from [0, 1]: a constant 1.0 in all four metric columns scores 0.69 on that check.

**Chart data loading.** Upstream's `compare_image` loads the agent's `.npy` plot data with `np.load(..., allow_pickle=True)`, so a crafted file runs code in the grader and can write its own score on all 40 chart tasks. Here (and in commit `50d3cfe` on the fork, so both sides of parity grade the same way) the file is unpickled with only numpy arrays, dtypes and scalars allowed. That is all `Plotprocess` writes: checked on 19 common chart types made with matplotlib, pandas and seaborn in the task image (at `e81dda8`), and on all 41 gold `.npy` files at `7587cd6`, which load exactly as with `np.load`. A file that doesn't load scores the numpy check 0, as a missing one does. `tests/test_grader_npy.py` covers a crafted file.

**Chart checks grade the chart the task asks for.** Upstream's `compare_image` first compares pixels, but looks for the gold file's name (`result.png`) among the outputs, and none of the 41 chart checks' outputs has that name. So the task's own file (`output.png`) was never opened, an exact copy of the reference chart scored 0 there, and the check fell through to the plot data (`.json`, `.npy`) that `Plotprocess.plot_process` writes, which scored even when the chart itself was never saved. Here (and in commits `dc37daa` and `6e4b26d` on the fork, so both sides of parity grade the same way) the output is compared with its gold file directly, and a chart file that is missing or can't be read scores 0 on that check. Every chart task's instruction names the chart file it must save. A chart that differs from the reference in pixels is still graded on its plot data, as upstream does. `tests/test_grader_chart.py` covers an exact copy without plot data (1.0), plot data without the chart (0), an empty chart file (0) and a redrawn chart with its plot data (1.0). Reported in the review of this PR.

**Upstream issues found (fixed on the fork for the original side of parity; the adapter does not depend on them):**
- Debian 11 packages moved to `archive.debian.org`, so `apt-get` in upstream's agent images fails with 404s and no image builds. The adapter's Dockerfile and the fork point apt at the archive.
- `evaluate.py` reads a `steps` field that the Claude Code and Codex runners never write, so grading their results raises `KeyError`.

**Differences from upstream's harness.**
- Upstream's container runs the agent as a non-root user named after the host user, to keep bind-mounted files owned by them. Here the agent runs as root in its own image; nothing is bind-mounted.
- Upstream sets no CPU or memory limits. Here each task has 2 CPUs and 4, 8 or 16 GB of memory (by the size of the largest input file), and storage sized to the domain data. For parity, the fork's runner applies the same CPU and memory limits.
- Upstream's Claude Code and Codex runners stop the CLI after 3600 s and grade the files it saved; Harbor's 3600 s agent timeout does the same.

**Agent network access.** The agent has network access (it needs the model API), as in upstream, whose runners start the agent container on Docker's default network. Upstream's gold files are public in its GitHub repository (`testbed/gold/<task id>/`), so an agent that found them could copy a task's answer and score 1.0. The instruction doesn't name the benchmark, and the gold files never enter the agent's container. Harbor can limit the agent to the model API (`network_mode = "allowlist"`); this adapter keeps upstream's open network so that both sides of parity run the same way.

**Model ID.** The guide asks for a dated model ID. Parity runs through the 2077AI API, which accepts only the name `deepseek-v4.1-flash` (the dated `deepseek-v4-1-flash-261214` returns "no available channel"); its responses report the dated name, which is recorded for each run on both sides. Both sides use the same name through the same API on the same days, and runs alternate between the sides (see Order). With `ANTHROPIC_BASE_URL` set, Harbor's `claude-code` agent, and the fork's runner, which copies its launch, point Claude Code's Sonnet, Opus, Haiku and Fable aliases and its subagent model at the same model, so every request goes to `deepseek-v4.1-flash`.

**Trials without a reward.** A check that fails, crashes or runs out of time scores 0 inside `evaluate.py`, as upstream does, so an agent's answer always gets a reward. `tests/test.sh` writes none only when the grader itself can't run: a task config it can't read, or the verifier container failing (for example running out of memory on an enormous output file). Such a trial ends with a verifier error. How Harbor's job mean treats it depends on the version: Harbor 0.25.0 (`aggregate_reward_dicts`) counts it as 0, and from 0.26.0 it is left out of the mean. Each parity run is checked to have a reward for all 50 tasks on the Harbor side, as on the original side.

**Comparability.** The paper's numbers cover all 344 tasks, private ones included, so they can't be compared directly with scores on these 230 public tasks.

## Installation / Prerequisites

- Docker, installed and running, with room for the images: about 4.6 GB of shared base layers plus each domain's data (17.3 GB for all 230 tasks).
- Harbor 0.27.0, the only version tested. The tasks grade in a separate container (`[verifier] environment_mode = "separate"` with the top-level `artifacts` list in `task.toml`), built from `environment/` because `tests/` has no Dockerfile. From Harbor's source, 0.25.0 and 0.26.x should work as well, but they have not been run: 0.22.0 and 0.23.0 build the separate verifier from `tests/` only, so every trial would fail there; 0.24.0 falls back to `environment/`, and 0.25.0 also drops symlinks that point outside an artifact when copying it into the verifier.
- Python 3.12+ and `uv`. Install the adapter's dependencies with:
  ```bash
  cd src/agenticdatabench
  uv sync
  ```
- Network access to GitHub and Hugging Face (generation and image builds).
- An API key for the agent, e.g. `ANTHROPIC_API_KEY` for Claude Code.

## Troubleshooting

- **`apt-get` fails with 404s while building.** The Dockerfile points apt at `archive.debian.org`; an older copy of a task, or upstream's own images, still use `deb.debian.org`.
- **A data download fails its hash check.** `fetch_data.py` retries 5 times; a persistent mismatch means the dataset revision in `data_manifest.tsv` changed. Regenerate the tasks.
- **A big task runs out of memory.** The largest loan_risk inputs are 1.5–1.8 GB CSVs, and those tasks ask for 16 GB, which Docker Desktop's default VM may not have.

## Citation

```bibtex
@article{sun2026agenticdatabench,
      title={AgenticDataBench: A Comprehensive Benchmark for Data Agents},
      author={Zhaoyan Sun and Shan Zhong and Daizhou Wen and Jiaxing Han and Guoliang Li and Ying Yan and Peng Zhang and Yu Su and Xiang Qi and Baolin Sun and Chengyuan Yang and Tao Fang and Huaiyu Ruan},
      year={2026},
      journal={VLDB}
}
```

## Authors & Contributions

- **Adapter:** [@Pranavv-dev](https://github.com/Pranavv-dev) (Pranav Vashistha).
- **Benchmark:** the AgenticDataBench authors (see [Citation](#citation)).
- **AI use:** Claude Code wrote most of the adapter code and tests, ran the oracle checks and the adversarial check of the excluded tasks; the author reviewed the results.
- Issues and improvements are welcome via the adapters repository.

## Acknowledgement

API inference compute for running parity tests is generously supported by [2077AI](https://www.2077ai.com/) (https://www.2077ai.com/).
