# EEGAgentBench Adapter

## Overview

EEGAgentBench tests whether an LLM agent can analyze EEG recordings with a fixed set of signal tools. The agent never gets the raw signal. It calls tools that return numbers, such as the power in each frequency band, and submits its answer in a fixed format.

The adapter turns five of the six task types into 884 Harbor tasks:

| Type | Question | Source data | Tasks | Reward |
|---|---|---|---:|---|
| T1 | Multiple-choice question about EEG, no recording and no tools | MedMCQA | 38 | 1 if correct, else 0 |
| T2 | Is a 2 s segment clean, or does it have an eye or muscle artifact? | EEGdenoiseNet | 300 | 1 if correct, else 0 |
| T4 | Alzheimer's disease, frontotemporal dementia or healthy? | OpenNeuro ds004504 | 69 | 1 if correct, else 0 |
| T5 | When do the seizures start and end? | CHB-MIT | 280 | Event-F1 of the recording |
| T6 | Which sleep stage is each 30 s epoch of the night? | Sleep-EDFx | 197 | Macro-F1 of the night over five stages |

T3 (188 tasks) is excluded because of the terms of its recordings (see Notes & Caveats).

## What is EEGAgentBench?

EEGAgentBench comes from the Institute of Computing Technology, Chinese Academy of Sciences. It has 1,072 tasks from six public datasets and gives the agent ten signal tools.

- Paper: [arXiv 2609.31632](https://arxiv.org/abs/2609.31632)
- Code: [528why/EEGAgentBenchmark](https://github.com/528why/EEGAgentBenchmark), used here at commit `279601a3`
- Data: [whhhy123/EEGAgentBenchmark](https://huggingface.co/datasets/whhhy123/EEGAgentBenchmark), used here at revision `7df779ac`

The paper reports one score per task type: accuracy for T1, Macro-F1 for T2, T3, T4 and T6, and Event-F1 averaged over subjects for T5. Its Overall score is the mean of all six, so this adapter cannot compute it without T3.

## Adapter Features

- **Two containers.** The agent works in `main`. A second container, `eeg-tools`, holds the recording and serves the original tools over MCP. Tool code, names and descriptions are the original ones.
- **Submission.** The agent answers by calling `submit_final_answer` on the same server. The server applies the limits of the original agent loop: 999 tool calls, two reminders for an empty answer and three more tries if an answer does not fit the schema.
- **Separate verifier.** Harbor copies the answer from `eeg-tools` to a third container, where `tests/evaluate.py` scores it with the original evaluation code.
- **Checked downloads.** Each recording is downloaded when `eeg-tools` is built and compared with a stored sha256.
- **Parity agent.** `eeg_native_agent.py` runs the original agent loop inside the `main` container and sends its tool calls to `eeg-tools`.

## Generated Task Structure

```
datasets/eegagentbench/
└── t5-1ee90ae1/                   # type + first 8 characters of sha256(original task ID)
    ├── task.toml
    ├── instruction.md             # short note on the MCP tools, then the original prompt
    ├── environment/
    │   ├── Dockerfile             # agent container
    │   ├── requirements.txt
    │   ├── docker-compose.yaml
    │   └── eeg-tools/             # MCP server, recording download, task files
    ├── solution/
    │   ├── solve.sh, oracle.py    # submits the correct answer over MCP
    │   └── oracle_answer.json
    └── tests/
        ├── Dockerfile, requirements.txt
        ├── test.sh, evaluate.py
        └── scenario-*.jsonl, answer_key-*.jsonl
```

The original task ID is in `task.toml` as `upstream_scenario_id`.

## Run Evaluation / Harness

The dataset is not in the Harbor registry yet. Create the tasks first (next section), then run from the repository root:

```bash
# all tasks with the oracle agent, which submits the correct answers
harbor run -c src/eegagentbench/run_eegagentbench.yaml

# one task
harbor run -p datasets/eegagentbench/t2-033796b4 -a oracle

# another agent; it has to support MCP
harbor run -p datasets/eegagentbench -a claude-code -m <model>
# then get the paper's scores from that job; don't use the mean reward for T5 (see below)
(cd src/eegagentbench && uv run python metric.py ../../jobs/<job-dir>)
```

Harbor's mean reward is not the paper's score. It mixes all task types, and for T2 and T4 it is the accuracy, while the paper reports Macro-F1. For T5 it is the mean of the per-recording rewards, and a recording without seizures scores 1 for an empty list: an agent that submits an empty list for every recording gets 0.5 there, because half of the recordings have no seizure, while its official Event-F1 is 0. For T1 and T6 the mean reward of the type is the paper's score, as long as every trial submitted an answer. Use `metric.py` for the paper's scores. It can score T2 and T4 only if the job has at least one task of every class, and T1 only if A, B, C and D each occur as a correct answer.

## Usage: Create Task Directories

```bash
cd src/eegagentbench
uv run eegagentbench --output-dir ../../datasets/eegagentbench                          # all 884
uv run eegagentbench --output-dir ../../datasets/eegagentbench-parity --split parity    # 85
uv run eegagentbench --output-dir ../../datasets/eegagentbench-t5 --tasks T5 --limit 3
uv run eegagentbench --output-dir ../../datasets/eegagentbench-one --task-ids t6-c96cb51f
```

`--task-ids` also takes original task IDs. Existing task directories are kept unless `--overwrite` is given. The first run clones the original repository into `~/.cache/harbor-eegagentbench`; `--source-dir` uses an existing checkout at the same commit instead.

## Comparison with Original Benchmark (Parity)

The scores of the two sides match: for every task type, the ranges of the three run scores overlap. The runs are from 28 December 2026. Adapter PR: [harbor-index/adapters#91](https://github.com/harbor-index/adapters/pull/91).

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T1 Accuracy | 3 | 12 (31.6%) | 0.750 ± 0.000 | 0.778 ± 0.028 |
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T2 Macro-F1 | 3 | 18 (6.0%) | 0.637 ± 0.013 | 0.668 ± 0.043 |
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T4 Macro-F1 | 3 | 15 (21.7%) | 0.274 ± 0.051 | 0.327 ± 0.032 |
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T5 Event-F1 (subject average) | 3 | 20 (7.1%) | 0.491 ± 0.091 | 0.400 ± 0.061 |
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T6 Macro-F1 | 3 | 20 (10.2%) | 0.405 ± 0.008 | 0.387 ± 0.008 |

Scores are mean ± sample SEM over three runs. The scores of the single runs are:

| Task | Original runs | Harbor runs |
|------|---------------|-------------|
| T1 | 0.750, 0.750, 0.750 | 0.750, 0.833, 0.750 |
| T2 | 0.611, 0.648, 0.653 | 0.750, 0.648, 0.607 |
| T4 | 0.372, 0.250, 0.200 | 0.386, 0.276, 0.319 |
| T5 | 0.361, 0.444, 0.667 | 0.475, 0.444, 0.280 |
| T6 | 0.411, 0.415, 0.388 | 0.400, 0.372, 0.388 |

The scores come from `metric.py --parity`. All 85 tasks were valid in all six runs, and no task was rerun or dropped. In T6 the model gave no usable answer in 12 of the 60 original trials and 16 of the 60 Harbor trials. These trials are valid and count as a night of only Wake on both sides, as in the original code. Harbor's own reward is 0 for them, so the mean T6 reward of the Harbor jobs is lower than the score in the table (0.386, 0.337 and 0.364 for the three runs). The served model was `deepseek-v4-1-flash-261214` in every check before and after a run.

**Claude Code.** The parity agent does not read `instruction.md`, so Claude Code 2.1.358 also ran once on the 85 parity tasks with the same model. It used Harbor's default settings and the normal time limits, on Harbor 0.27.0 and local Docker. To save time, the Claude Code binary was mounted from the host. All 85 trials finished and submitted an answer. This run is not part of the parity comparison.

| Task | Metric | Claude Code, one run |
|------|--------|----------------------|
| T1 | Accuracy | 0.833 |
| T2 | Macro-F1 | 0.561 |
| T4 | Macro-F1 | 0.312 |
| T5 | Event-F1 | 0.767 |
| T6 | Macro-F1 | 0.563 |

T5 and T6 are higher than in any run of the parity agent. The logs show no web access. In T1 to T5 it only used the EEG tools, and in some T6 tasks it also wrote scripts and started subagents. The model often guessed the source dataset: it named it in all T4 and T6 tasks and in 12 of the 20 T5 tasks. In one T5 task it also remembered the seizure times of two other CHB-MIT recordings, but it did not use them in its answer.

**Tasks.** The parity split has 85 of the 884 tasks (9.6%): 12 of T1 (3 for each correct letter), 18 of T2 (6 per class), 15 of T4 (5 per class), 20 of T5 (10 with seizures, 10 without) and 20 of T6. It takes the tasks whose original IDs have the smallest sha256, separately for each class in T1, T2, T4 and T5, and over all nights in T6.

**Agent.** Both sides run the original agent loop with the settings in `parity_agent.yaml`. The original side uses `eeg-bench run` from the [original repository](https://github.com/528why/EEGAgentBenchmark/tree/279601a3b689437f2484f50b025ea0fefcbb83ef), the Harbor side uses `eeg_native_agent.py`. `OPENAI_API_KEY` has to be a key for the `base_url` in `parity_agent.yaml`, not an OpenAI key.

**Runs.** Before the first Harbor run, five tasks, one of each type, were run on both sides. The order of the full runs was original run 1, Harbor run 1, original run 2, Harbor run 2, original run 3, Harbor run 3. Before and after every run, `served_model.py` sent one short request with the parity settings and saved the `model` field of the reply in `parity-served-model.jsonl`. Both sides ran on the same computer, the Harbor side with Harbor 0.27.0 and local Docker, 4 tasks at a time. Two things differed from the commands below, only to save time: the original side was split into 13 parts that ran at the same time, and the parity agent installed the same pinned packages from a local folder.

The first attempt at Harbor run 1 was stopped after about 30 tasks and is not counted, because some images held a file of another task (see Notes & Caveats). After the fix, the files in the images of all 85 tasks were compared with the dataset, and Harbor run 1 was started again from the beginning. The original side does not use these images.

Original side (the recordings take 2.3 GB). These commands do the first full run. For the next two, replace `run1` with `run2` and `run3`:

```bash
cd src/eegagentbench
export OPENAI_API_KEY=<key>
uv run python parity_subset.py --out parity-upstream
uvx --from huggingface_hub hf download whhhy123/EEGAgentBenchmark $(cat parity-upstream/files.txt) \
    --repo-type dataset --revision 7df779ac14573a61be9eb29c6ba2f84bc890c0d0 --local-dir parity-data
uv run python served_model.py --label "original run1 start"
for t in T1 T2 T4 T5 T6; do
  uv run eeg-bench run --scenario parity-upstream/scenarios/$t.jsonl --agent parity_agent.yaml \
      --tools parity-upstream/tools.yaml --data-root parity-data --output parity-upstream/run1 --non-official
done
# rerun the invalid tasks of this run first (see Failed runs), then:
uv run python served_model.py --label "original run1 end"
```

Harbor side, from the repository root after creating the parity tasks:

```bash
export OPENAI_API_KEY=<key>
(cd src/eegagentbench && uv run python served_model.py --label "harbor run1 start")
PYTHONPATH=src/eegagentbench harbor run -p datasets/eegagentbench-parity \
    -a eeg_native_agent:EegNativeAgent --agent-kwarg agent_config=src/eegagentbench/parity_agent.yaml \
    --agent-timeout-multiplier 4 --job-name parity-run1
# rerun the invalid tasks of this run first (see Failed runs), then:
(cd src/eegagentbench && uv run python served_model.py --label "harbor run1 end")
```

**Failed runs.** On both sides, a run of a task is invalid if the model API fails. On the Harbor side it is also invalid if the `eeg-tools` service fails, the agent times out or the server does not take the answer. A tool error that goes back to the model as an observation, such as a bad argument or an unknown tool, is not a failure on either side. In each run, an invalid task is run again at most twice, the same way on both sides, right after the first pass and before the end log of the run. On the original side, run `eeg-bench run` for that task type with `--resume-dir parity-upstream/run1/<run-dir>`, which appends the new attempts to its `runs.jsonl`. The type of a run directory is in its `run_config.yaml`. On the Harbor side, run the same `harbor run` command again with `-i <task name>` for each invalid task and `--job-name parity-run1-rerun1`, and `parity-run1-rerun2` for a second rerun. Do not use `harbor run -r` or `harbor job resume -f` for this: both delete the failed trial, and `metric.py` would not count that attempt. A task that is still invalid after three attempts in any run is dropped from every run on both sides.

When all runs are done, `metric.py` applies this rule and scores both sides:

```bash
cd src/eegagentbench
uv run python metric.py --parity \
    --original-run parity-upstream/run1/*/runs.jsonl --original-run parity-upstream/run2/*/runs.jsonl \
    --original-run parity-upstream/run3/*/runs.jsonl \
    --harbor-run ../../jobs/parity-run1 ../../jobs/parity-run1-rerun1 \
    --harbor-run ../../jobs/parity-run2 --harbor-run ../../jobs/parity-run3
```

Each `--harbor-run` takes the first job of a run followed by its rerun jobs, in order. `metric.py` lists the dropped tasks and reports for each run how many tasks were attempted, valid, rerun and dropped. It scores every run on the split without the dropped tasks and gives mean ± sample SEM per type and whether the ranges of the two sides overlap. If a task that was not dropped is missing or still has attempts left, it lists it by Harbor task name and original ID and stops. A dropped task is not asked for again. If the drops remove every task of one class, that type has no defined score, and `metric.py` says so instead of giving one.

## Notes & Caveats

**Excluded tasks.** T3 uses the Bonn recordings. Their terms prohibit commercial use, and a public Harbor dataset cannot enforce that.

**Changes to the prompts.** The original record IDs follow the correct answers: in T2, records 1 to 100 are clean, 101 to 200 have eye artifacts and 201 to 300 have muscle artifacts. In T4 they are the subject numbers of the public dataset, which are grouped by diagnosis. The adapter gives every record the same ID (`EPOCH_00001` in T2, `EEG_0001` in T4, T5 and T6). It also removes the dataset name and source from the T6 prompts. `parity_subset.py` makes the same changes for the original side.

Every `instruction.md` also starts with a short note that tells the agent to use the MCP tools instead of the original JSON blocks. The parity agent does not read `instruction.md`, so the prompts in the parity runs are the same on both sides.

**Public answers.** The answer keys are public on GitHub and Hugging Face, and the agent has public network access. The tasks do not restrict it, because Harbor's Daytona environment does not support a network allowlist for tasks with a compose file. The task image and the prompt contain no benchmark name, original task ID or dataset link, but this does not stop an agent from searching the web. Each T1, T4 and T6 prompt matches exactly one row of the public scenario files of the original repository, whose answer keys are in the same repository. In T4 and T6 the age, sex, recording length or night are enough for that. Check the agent's log if this matters. The parity agent copies the original package and the scenario file into the container, but its model only sees the prompt and the tool replies.

**No answer.** The reward is 0 if the agent never submits an answer. The one exception is an agent that uses up the tool-call budget: as in the original loop, the server then records an empty answer. An answer without the required field, or one the original evaluation code cannot read, is scored as an empty answer: 0 for T1, T2, T4 and T5, and a night of only Wake for T6, as the original code scores it (about 0.1). An empty list is a valid T5 answer. `metric.py` follows the original rules for every trial: a missing T5 answer counts as no seizure, and a missing T6 answer as a night of only Wake, also when nothing was submitted. If the original code stops with an error on an answer, `metric.py` counts that answer as missing.

**T1 questions without their image.** Four T1 questions refer to an EEG image that the original benchmark does not include: `t1-0921cd89`, `t1-2f367ed2`, `t1-8c50a940` and `t1-f7831b7d`. They are kept unchanged.

**T5 reward.** Event-F1 counts a predicted seizure as correct if it overlaps a real one, with a tolerance of 30 s before and 60 s after the real one. Half of the T5 recordings have no seizure. If the agent submits an empty list for one, the original code has no Event-F1 for that recording and the reward is 1. The official score counts events per subject and is not affected.

**T6 reward.** The reward is the original per-night Macro-F1 over the five sleep stages, which the paper averages over nights. A stage that is in neither the correct answer nor the prediction counts as F1 0, so on the 19 of the 197 nights without N3 sleep even the correct answer scores 0.8. `verifier/result.json` also has the Macro-F1 over the stages that are present (`macro_f1_present_stages`) and Cohen's kappa.

**Limits.** The agent gets 15 min for T1, 30 min for T2, 1 h for T4 and 3 h for T5 and T6. The original has no time limit, so the parity command multiplies these limits by 4. An answer submitted before the timeout counts. The original loop also allows at most three tool calls per model reply and 1,000 replies. Those two limits apply to the parity agent only.

**Oracle results.** With Harbor 0.28.0 and Docker, the `oracle` agent ran on all 884 tasks at commit `45fb48e`, without exceptions or retries. Its answers were graded again with the current `evaluate.py`: the reward is 1.0 on all 687 T1, T2, T4 and T5 tasks and on 178 T6 tasks, and 0.8 on the 19 T6 nights without N3 (mean 0.9957, T6 mean 0.9807). These nights are `t6-153b76db`, `t6-220efa20`, `t6-2355cb76`, `t6-3869ad91`, `t6-45bc994f`, `t6-4878d99e`, `t6-5a4e6c9f`, `t6-79f9a622`, `t6-85bfb651`, `t6-8fbfed54`, `t6-ad45feff`, `t6-c6a01741`, `t6-c96cb51f`, `t6-cfa52695`, `t6-d230bdf3`, `t6-df6137b8`, `t6-e48bf5d0`, `t6-f40ede95` and `t6-ff11ea8e`. `metric.py` gives 1.0 for T1, T2, T4 and T5 and 0.9807 for T6. With the current code and Harbor 0.27.0, `oracle` ran on the 85 parity tasks without exceptions: 1.0 on 84 tasks and 0.8 on `t6-153b76db`, a night without N3. The `nop` agent, which submits nothing, scored 0 on one task of each type.

The full run is from before the file names were changed (see the next paragraph), so it does not show that every image held its own recording.

**File names.** Docker's builder takes a file for unchanged if its path, size and modification time are the same as in an earlier build. Files such as `signal.json` had the same name in every task, and some also had the same size and time, so an image could get the file of another task. Now every file in the Docker build folders that differs between tasks has the hash of the task in its name, and a test checks this. The files in the images of the 85 parity tasks were compared with the dataset and all are correct.

**Not tested yet.** No task has been run on Daytona. The images of the 799 tasks outside the parity split have not been checked since the file names changed.

## Installation / Prerequisites

- Docker with Compose
- Python 3.12 or newer and `uv`
- Harbor (`uv tool install harbor`); tested with 0.27.0 and 0.28.0

T5 and T6 tasks request 8 GB of memory, T2 and T4 request 4 GB and T1 requests 2 GB. All recordings together are 24.2 GB, and the largest is 177 MB. Building the images needs access to Docker Hub, the Debian package servers, PyPI, GitHub and Hugging Face.

## Troubleshooting

- `could not download ...` while building `eeg-tools`: the recording could not be downloaded. The lines above it give the reason. Build again.
- `/state/final_answer.json from the eeg-tools service was not found`: Harbor could not copy the answer out of `eeg-tools`. The error is in `trial.log` in the trial directory.
- `harbor lint` reports every `docker-compose.yaml` as invalid: it needs a newer Docker Compose. 2.24 fails, 5.8.1 works.

## Citation

```bibtex
@misc{wu2026eegagentbench,
  title  = {EEGAgentBench: Benchmarking LLM Agents on Short- and Long-Horizon EEG Analysis},
  author = {Wu, Huyu and Weng, Weining and Liu, Yuchen and Chen, Yiqiang and Gu, Yang},
  year   = {2026},
  eprint = {2609.31632},
  archivePrefix = {arXiv}
}
```

Please also cite the source datasets: MedMCQA (MIT), EEGdenoiseNet (CC0 1.0), OpenNeuro ds004504 (CC0 1.0), CHB-MIT (ODC-By 1.0) and Sleep-EDFx (ODC-By 1.0).

## Authors & Contributions

Adapter author: Yupeng Tang ([@yupengtang](https://github.com/yupengtang)). EEGAgentBench is by Huyu Wu, Weining Weng, Yuchen Liu, Yiqiang Chen and Yang Gu.
