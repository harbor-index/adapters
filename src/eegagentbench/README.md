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
| T6 | Which sleep stage is each 30 s epoch of the night? | Sleep-EDFx | 197 | Macro-F1 of the night |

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
        └── scenario.jsonl, answer_key.jsonl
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

# the per-type scores of the paper
(cd src/eegagentbench && uv run python metric.py ../../jobs/<job-dir>)
```

Harbor's own mean reward mixes all task types, so use `metric.py` to compare with the paper. It can score T2 and T4 only if the job has at least one task of every class, and T1 only if A, B, C and D each occur as a correct answer.

## Usage: Create Task Directories

```bash
cd src/eegagentbench
uv run eegagentbench --output-dir ../../datasets/eegagentbench                          # all 884
uv run eegagentbench --output-dir ../../datasets/eegagentbench-parity --split parity    # 140
uv run eegagentbench --output-dir ../../datasets/eegagentbench-t5 --tasks T5 --limit 3
uv run eegagentbench --output-dir ../../datasets/eegagentbench-one --task-ids t6-c96cb51f
```

`--task-ids` also takes original task IDs. Existing task directories are kept unless `--overwrite` is given. The first run clones the original repository into `~/.cache/harbor-eegagentbench`; `--source-dir` uses an existing checkout at the same commit instead.

## Comparison with Original Benchmark (Parity)

Parity has not been run. The plan below still needs the Harbor team's approval in [PR 91](https://github.com/harbor-index/adapters/pull/91).

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T1 Accuracy | 0 | 38 (100%) | TBD | TBD |
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T2 Macro-F1 | 0 | 30 (10.0%) | TBD | TBD |
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T4 Macro-F1 | 0 | 24 (34.8%) | TBD | TBD |
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T5 Event-F1 (subject average) | 0 | 28 (10.0%) | TBD | TBD |
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T6 Macro-F1 | 0 | 20 (10.2%) | TBD | TBD |

**Tasks.** The parity split has 140 of the 884 tasks (15.8%): all 38 of T1, 30 of T2 (10 per class), 24 of T4 (8 per class), 28 of T5 (14 with seizures, 14 without) and 20 of T6. It takes the tasks whose original IDs have the smallest sha256, separately for each class in T2, T4 and T5.

**Agent.** Both sides run the original agent loop with the settings in `parity_agent.yaml`. The original side uses `eeg-bench run` from the [original repository](https://github.com/528why/EEGAgentBenchmark/tree/279601a3b689437f2484f50b025ea0fefcbb83ef), the Harbor side uses `eeg_native_agent.py`. `OPENAI_API_KEY` has to be a key for the `base_url` in `parity_agent.yaml`, not an OpenAI key.

**Runs.** Five tasks on both sides first, then one full run per side, then two more per side. Results will be reported as mean ± sample SEM, and the ranges of the run scores on the two sides have to overlap. A run with a standard CLI agent will follow.

Original side (the recordings take 3.0 GB). These commands do the first full run. For the next two, replace `run1` with `run2` and `run3`:

```bash
cd src/eegagentbench
export OPENAI_API_KEY=<key>
uv run python parity_subset.py --out parity-upstream
uvx --from huggingface_hub hf download whhhy123/EEGAgentBenchmark $(cat parity-upstream/files.txt) \
    --repo-type dataset --revision 7df779ac14573a61be9eb29c6ba2f84bc890c0d0 --local-dir parity-data
for t in T1 T2 T4 T5 T6; do
  uv run eeg-bench run --scenario parity-upstream/scenarios/$t.jsonl --agent parity_agent.yaml \
      --tools parity-upstream/tools.yaml --data-root parity-data --output parity-upstream/run1 --non-official
done
uv run python metric.py --parity --upstream-runs parity-upstream/run1/*/runs.jsonl
```

Harbor side, from the repository root after creating the parity tasks:

```bash
export OPENAI_API_KEY=<key>
PYTHONPATH=src/eegagentbench harbor run -p datasets/eegagentbench-parity \
    -a eeg_native_agent:EegNativeAgent --agent-kwarg agent_config=src/eegagentbench/parity_agent.yaml \
    --agent-timeout-multiplier 4
(cd src/eegagentbench && uv run python metric.py --parity ../../jobs/<job-dir>)
```

`metric.py` leaves out trials of the parity agent that ended with an error, and `--parity` fails until all 140 tasks have a result. To repeat failed tasks on the original side, run `eeg-bench run` for that task type only and add `--resume-dir parity-upstream/run1/<run-dir>`. The type of a run directory is in its `run_config.yaml`. On the Harbor side, use `harbor job resume -p jobs/<job-dir> -f <error type>` with the same `PYTHONPATH`.

## Notes & Caveats

**Excluded tasks.** T3 uses the Bonn recordings. Their terms prohibit commercial use, and a public Harbor dataset cannot enforce that.

**Changes to the prompts.** The original record IDs follow the correct answers: in T2, records 1 to 100 are clean, 101 to 200 have eye artifacts and 201 to 300 have muscle artifacts. In T4 they are the subject numbers of the public dataset, which are grouped by diagnosis. The adapter gives every record the same ID (`EPOCH_00001` in T2, `EEG_0001` in T4, T5 and T6). It also removes the dataset name and source from the T6 prompts. `parity_subset.py` makes the same changes for the original side.

Every `instruction.md` also starts with a short note that tells the agent to use the MCP tools instead of the original JSON blocks. The parity agent does not read `instruction.md`, so the prompts in the parity runs are the same on both sides.

**Public answers.** The answer keys are public on GitHub and Hugging Face, and the agent has public network access. The tasks do not restrict it, because Harbor's Daytona environment does not support a network allowlist for tasks with a compose file. The task image and the prompt contain no benchmark name, original task ID or dataset link, but this does not stop an agent from searching the web. In T4, the age, sex and recording length in the prompt are enough to find the subject in the public dataset. Check the agent's log if this matters. The parity agent copies the original package and the scenario file into the container, but its model only sees the prompt and the tool replies.

**No answer.** The reward is 0 if the agent submits nothing, leaves out the required field, or submits something the original evaluation code cannot read. An empty list is a valid T5 answer. `metric.py` follows the original rules instead: a missing T5 answer counts as no seizure, and a missing T6 answer as a night of only Wake, which scores about 0.1. If the original code stops with an error on an answer, `metric.py` counts that answer as missing.

**T1 questions without their image.** Four T1 questions refer to an EEG image that the original benchmark does not include: `t1-0921cd89`, `t1-2f367ed2`, `t1-8c50a940` and `t1-f7831b7d`. They are kept unchanged.

**T5 reward.** Event-F1 counts a predicted seizure as correct if it overlaps a real one, with a tolerance of 30 s before and 60 s after the real one. Half of the T5 recordings have no seizure. If the agent submits an empty list for one, the original code has no Event-F1 for that recording and the reward is 1. The official score counts events per subject and is not affected.

**T6 reward.** The original Macro-F1 averages five sleep stages. 19 of the 197 nights have no N3 sleep, so even the correct answer scores 0.8 there. The reward averages only the stages found in the correct answer or the prediction, so the correct answer scores 1. `metric.py` uses the original definition, and `verifier/result.json` has both values.

**Limits.** The agent gets 15 min for T1, 30 min for T2, 1 h for T4 and 3 h for T5 and T6. The original has no time limit, so the parity command multiplies these limits by 4. An answer submitted before the timeout counts. The original loop also allows at most three tool calls per model reply and 1,000 replies. Those two limits apply to the parity agent only.

**Oracle results.** With Harbor 0.28.0 and Docker, the `oracle` agent scored 1.0 on all 846 T2, T4, T5 and T6 tasks, without exceptions. That run used commit `161188c`, before T1, the neutral record IDs, the verifier image and the no-answer rule were added. At commit `45fb48e` the `oracle` agent scored 1.0 on six sample tasks from all five types, and the `nop` agent, which submits nothing, scored 0 on four. A full run of the 884 tasks at `45fb48e` is in progress, and its result will be posted in PR 91.

**Not tested yet.** No agent has been run with a real model, and no task has been run on Daytona. The commands in this README were run with a fake model server: the original side on all 140 parity tasks, the parity agent on three tasks and Claude Code on two. On the slow connection used, Claude Code also needed `--agent-setup-timeout-multiplier 6` to install.

## Installation / Prerequisites

- Docker with Compose
- Python 3.12 or newer and `uv`
- Harbor (`uv tool install harbor`); tested with 0.28.0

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
