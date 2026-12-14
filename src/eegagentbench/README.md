# EEGAgentBench Adapter

## Overview

EEGAgentBench tests whether an LLM agent can analyze EEG recordings using a fixed set of signal tools. The agent never gets the raw signal. It calls the tools for numbers such as the power in each frequency band, or for a list of short events like spikes, and then returns its answer as JSON in a fixed format.

This adapter covers five of the six task types, which give 884 Harbor tasks:

| Task | What the agent has to do | Data | Harbor tasks | Reward |
|---|---|---|---:|---|
| T1 | Answer a multiple-choice question about EEG, without tools | MedMCQA | 38 | 1 if right, else 0 |
| T2 | Say if a 2 s epoch is clean or has an eye or muscle artifact | EEGdenoiseNet | 300 | 1 if right, else 0 |
| T4 | Label a resting EEG as Alzheimer's, frontotemporal dementia or control | OpenNeuro ds004504 | 69 | 1 if right, else 0 |
| T5 | Find every seizure in a recording of 12 min to 4 h | CHB-MIT | 280 | Event-F1 of the record |
| T6 | Stage each 30 s epoch of a 5.7 to 23 h sleep recording | Sleep-EDFx | 197 | Macro-F1 of the night |

T3 (188 tasks) is not included. It uses the Bonn recordings, which are free for research and teaching only, with commercial use prohibited. Every build of a T3 task would download one of them, and anyone can run a public Harbor dataset for any purpose.

## What is EEGAgentBench?

EEGAgentBench comes from the Institute of Computing Technology, Chinese Academy of Sciences (paper: [arXiv 2609.31632](https://arxiv.org/abs/2609.31632), code: [528why/EEGAgentBenchmark](https://github.com/528why/EEGAgentBenchmark), data: [whhhy123/EEGAgentBenchmark](https://huggingface.co/datasets/whhhy123/EEGAgentBenchmark)). It has 1,072 instances built from six public datasets. On the five task types with recordings the agent gets ten deterministic tools: recording info, channel list, noise metrics, spectrum, band power, transient detection, temporal features, asymmetry, channel correlation and windowed features.

The paper gives one score per task type. T1 uses accuracy, T2 and T4 use Macro-F1 over all instances, and T6 uses the mean of each night's Macro-F1. T5 uses Event-F1, averaged over the 24 CHB-MIT subjects. A seizure counts as found if a predicted interval overlaps it, with 30 s of tolerance before it and 60 s after (these rules follow SzCORE, a standard for scoring seizure detection). The paper also averages the six scores into one Overall score. This adapter can't give that number because T3 is missing, so compare the scores per task type.

## Adapter Features

Every task runs two containers. The agent works in `main`, which has Python and an MCP client (MCP is the protocol agents such as Claude Code use to call outside tools). The recording is in the other one, `eeg-tools`, which serves the tools of the original benchmark over MCP. In this README, upstream means the original EEGAgentBench code. Names, descriptions and argument schemas of the tools come from the upstream code, and so do the replies. On 14 calls, covering T2, T4, T5 and T6, the MCP replies were identical to what the upstream code returns.

To answer, the agent calls `submit_final_answer` on the same server, with the fields of the task's output schema as arguments. The server follows the rules of the upstream loop (`runners/run_scenario.py`): at most 999 tool calls, two reminders when the answer is empty, three chances to repair an answer that doesn't fit the schema. After that the last answer is kept. Once an answer is recorded, the server refuses further calls.

`instruction.md` has the upstream system and user prompt, with a short note in front that says to use the MCP tools. I changed two things in the prompts, the record ID and the dataset name in T6. Notes & Caveats says why.

The verifier has its own image (`tests/Dockerfile`). Harbor copies the saved answer out of `eeg-tools` and `tests/evaluate.py` scores it with the upstream evaluators. The prediction is also kept in the trial's `verifier/result.json`, and `metric.py` uses that to compute the scores the paper reports.

The recording is downloaded while the `eeg-tools` image is built, from a pinned revision on Hugging Face. If its size or sha256 is wrong, the build fails.

`eeg_native_agent.py` is a Harbor agent for the parity runs. It runs the original agent (upstream prompt, model client, parser and turn loop) inside the `main` container and sends its tool calls to `eeg-tools`. I ran it and `eeg-bench run` against a fake model server that gives fixed replies, on one task of each type. The requests the server got from the two were identical.

## Generated Task Structure

```
datasets/eegagentbench/
└── t5-1ee90ae1/
    ├── task.toml                  # MCP server, artifact, resources, timeouts
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile             # agent container
    │   ├── requirements.txt       # MCP client
    │   ├── docker-compose.yaml
    │   └── eeg-tools/
    │       ├── Dockerfile
    │       ├── server.py          # MCP server around the upstream tools
    │       ├── fetch_signal.py    # downloads and checks the recording
    │       ├── signal.json        # file path, revision, size, sha256
    │       └── scenario.jsonl, runtime.jsonl, tools.yaml, requirements.txt
    ├── solution/
    │   ├── solve.sh, oracle.py    # submits the gold answer over MCP
    │   └── oracle_answer.json
    └── tests/
        ├── Dockerfile, requirements.txt
        ├── test.sh, evaluate.py
        └── scenario.jsonl, answer_key.jsonl
```

The task name is the task type and the first 8 characters of the sha256 of the upstream scenario ID. The scenario ID itself is in `task.toml` under `upstream_scenario_id`.

The adapter code:

```
src/eegagentbench/
├── README.md, pyproject.toml, uv.lock
├── adapter_metadata.json, parity_experiment.json
├── run_eegagentbench.yaml
├── metric.py                  # official scores from Harbor jobs or upstream runs
├── parity_subset.py           # writes the parity split in upstream format
├── parity_agent.yaml          # agent settings for both sides of parity
├── eeg_native_agent.py        # Harbor agent that runs the original agent
├── run_eeg_native_agent.py    # its runner inside the task container
└── src/eegagentbench/
    ├── adapter.py, main.py, signal_files.json
    └── task-template/
```

## Run Evaluation / Harness

The dataset is not in the Harbor registry yet, so create the tasks first (next section). Then run these from the repository root.

```bash
# oracle: submits the right answers, so every reward should be 1
harbor run -c src/eegagentbench/run_eegagentbench.yaml

# any agent with MCP support
harbor run -p datasets/eegagentbench -a claude-code -m <model>

# one task
harbor run -p datasets/eegagentbench/t2-033796b4 -a claude-code -m <model>

# official scores for a finished job
cd src/eegagentbench && uv run python metric.py ../../jobs/<job-dir>
```

Use `metric.py` for numbers to compare with the paper. Harbor prints one mean reward over all tasks of the job, whatever their type. `metric.py` needs at least one task of every class to score T1, T2 and T4, so for a single task look at its reward.

## Usage: Create Task Directories

```bash
cd src/eegagentbench
uv sync
uv run eegagentbench --output-dir ../../datasets/eegagentbench                  # all 884
uv run eegagentbench --output-dir ../../datasets/eegagentbench-parity --split parity
uv run eegagentbench --output-dir ../../datasets/eegagentbench-long --tasks T5 T6
uv run eegagentbench --output-dir ../../datasets/eegagentbench-some --task-ids c1_seizure_chb01_03 t6-c96cb51f
```

The first run clones EEGAgentBench at commit `279601a3` into `~/.cache/harbor-eegagentbench`. With `--source-dir` it uses a checkout you already have, as long as it is at that commit. `--task-ids` takes upstream scenario IDs or Harbor task names, and `--limit N` writes only the first N tasks. Directories that already exist are kept unless you add `--overwrite`. This step downloads no recordings.

## Comparison with Original Benchmark (Parity)

Parity has not been run yet. This is my plan, and I'd like the Harbor team to confirm it in [the PR](https://github.com/harbor-index/adapters/pull/91) first.

The parity split has 140 of the 884 tasks (15.8%): all 38 of T1, 30 of T2 (10 per class), 24 of T4 (8 per class), 28 of T5 (14 with seizures, 14 without) and 20 of T6. Within a class I take the scenario IDs with the smallest sha256, so the split never changes. T6 has no classes, so it is the 20 smallest overall.

Both sides run the original agent with `parity_agent.yaml`: deepseek-v4.1-flash, temperature 0, at most 8192 output tokens, and the upstream text protocol, where the model writes its tool calls as JSON in its reply. The original side is `eeg-bench run` from [the upstream repository](https://github.com/528why/EEGAgentBenchmark/tree/279601a3b689437f2484f50b025ea0fefcbb83ef) on the files `parity_subset.py` writes. The Harbor side is `eeg_native_agent.py`. First both sides run the same 5 tasks, one per type, and I compare the answers. Then each side does one full run, and then two more. I'll report mean and sample SEM per task type, and count a task type as matched if the ranges of the two sides overlap.

The parity agent builds its prompt with the upstream code and doesn't read `instruction.md`. To cover that part I'll run Claude Code or Codex once on the same split afterwards.

Original side, from `src/eegagentbench`. `<data>` is any empty folder, and the recordings take 2.8 GB:

```bash
export OPENAI_API_KEY=<key>
uv run python parity_subset.py --out parity-upstream
uvx --from huggingface_hub hf download whhhy123/EEGAgentBenchmark $(cat parity-upstream/files.txt) \
    --repo-type dataset --revision 7df779ac14573a61be9eb29c6ba2f84bc890c0d0 --local-dir <data>
for t in T1 T2 T4 T5 T6; do
  uv run eeg-bench run --scenario parity-upstream/scenarios/$t.jsonl --agent parity_agent.yaml \
      --tools parity-upstream/tools.yaml --data-root <data> --output parity-upstream/run1 --non-official
done
uv run python metric.py --parity --upstream-runs parity-upstream/run1/*/runs.jsonl
```

Harbor side, from the repository root:

```bash
export OPENAI_API_KEY=<key>
(cd src/eegagentbench && uv run eegagentbench --output-dir ../../datasets/eegagentbench-parity --split parity)
PYTHONPATH=src/eegagentbench harbor run -p datasets/eegagentbench-parity \
    -a eeg_native_agent:EegNativeAgent --agent-kwarg agent_config=src/eegagentbench/parity_agent.yaml \
    --agent-timeout-multiplier 4
(cd src/eegagentbench && uv run python metric.py --parity ../../jobs/<job-dir>)
```

To run only the failed tasks again, add `--resume-dir parity-upstream/run1/<run-dir>` to the same `eeg-bench run` command. On the Harbor side it is `PYTHONPATH=src/eegagentbench harbor job resume -p jobs/<job-dir> -f <error type>`, with the error type Harbor printed.

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| eeg-native-agent@279601a3 | deepseek-v4.1-flash | T1 accuracy, T2/T4/T6 Macro-F1, T5 Event-F1 | TBD | 140 | TBD | TBD |

## Notes & Caveats

Changes to the prompts. Upstream numbers the records in order, and the prompt shows that number. In T2 records 1 to 100 are all clean, 101 to 200 all have eye artifacts and 201 to 300 all have muscle artifacts. In T4 the number is the subject number in ds004504, where the groups also come one after another. So someone who knows the order can answer without looking at the signal. Here every task has the same record ID (`EPOCH_00001` in T2, `EEG_0001` in the others). The T6 prompts also named Sleep-EDFx and the part of it the night comes from, and I took that out. Everything else is the upstream prompt. `parity_subset.py` makes the same two changes for the original side.

Public answers. The answer keys are on GitHub and Hugging Face, and the agent has internet access. An allowlist would be safer, but Harbor's Daytona environment doesn't support one for tasks with a compose file, and I couldn't test it on my machine either. What I did is keep hints out of the agent's container: there is no benchmark name, upstream package, scenario ID or dataset link in it. The T5 and T6 recordings are still public, so an agent that really wants to could try to find out which one it has. If that matters for your run, read the agent's log.

T6 reward. Upstream averages the F1 of all five sleep stages for every night. 19 of the 197 nights have no N3, and there even the gold answer only gets 0.8. The reward here averages over the stages that appear in the gold labels or in the prediction, as scikit-learn does by default, so the oracle gets 1.0 on every night. The upstream value is in `verifier/result.json` as `macro_f1_5_stages`, and `metric.py` uses that definition.

T5 reward. Half of the T5 records have no seizure. If the agent submits an empty list there, upstream has no Event-F1 for the record, and I score it 1. The official score is computed from event counts per subject, so it doesn't depend on this.

No answer. A trial without a usable answer gets reward 0 on every task type. That is the case when nothing was submitted, when the field the task asks for is missing or empty (an empty seizure list is a valid answer), or when the upstream scorer can't read what was submitted. `metric.py` handles these cases the way upstream does, as an empty prediction. For T6 that means a night of only Wake, which is about 0.1.

Timeouts. Upstream has no time limit. Here the agent gets 15 min for T1, 30 min for T2, 1 h for T4 and 3 h for T5 and T6. An answer that was submitted before the timeout still counts. For parity I raise the limits with `--agent-timeout-multiplier`, and `metric.py` leaves out every parity trial that ended with an error, such as a timeout or a model API that kept failing. Those have to be run again. With `--parity` it fails until all 140 are there.

Turn limits. The original agent loop runs at most three tool calls from one model reply and stops after 1,000 replies. Other agents don't have these two limits here, only the 999 tool calls.

Resources. `eeg-tools` loads the whole recording into memory. T5 and T6 tasks ask for 8 GB and T2 and T4 for 4 GB, which on some providers is for both containers together. The recordings add up to 24.2 GB: 16.9 GB for T5, 5.1 GB for T6, 2.2 GB for T4 and under 1 MB for T2. The largest is a T5 recording of 177 MB.

What I tested. With Harbor 0.28.0 and Docker I ran the `oracle` agent on six tasks covering all five types, including the 177 MB recording and a night without N3, and all scored 1. The `nop` agent, which submits nothing, scored 0 on a T1, a T2, a seizure-free T5 and a T6 task. Outside Docker I scored the gold answer, no answer and several malformed ones for all 884 tasks with `evaluate.py`. An earlier version of the adapter, without T1, scored 1.0 on all 846 tasks with the `oracle` agent. I'm running all 884 tasks of the current version now and will post the result in the PR.

## Installation / Prerequisites

- Docker with Compose
- Python 3.12 or newer and `uv`
- Harbor (`uv tool install harbor`). I used 0.28.0.

The images are about 180 MB for `main`, 530 MB for `eeg-tools` plus the recording, and 500 MB for the verifier. Tasks share most of the layers. To build them, Docker has to reach huggingface.co, github.com and PyPI.

## Troubleshooting

The `eeg-tools` build stops with "could not download ...": Hugging Face didn't deliver the right file in five attempts. The lines above it say why. Build again.

The verifier says "/state/final_answer.json from the eeg-tools service was not found": `eeg-tools` had stopped before Harbor collected the answer. Its log is in the trial directory.

`harbor lint` calls every `docker-compose.yaml` invalid: it needs a Docker Compose that knows `--no-env-resolution`. It failed for me with Compose 2.24 and worked with 5.8.1.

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

Please also cite the source datasets: MedMCQA (MIT), EEGdenoiseNet (CC0 1.0), OpenNeuro ds004504 (CC0 1.0), CHB-MIT (ODC Attribution 1.0) and Sleep-EDFx (ODC Attribution 1.0). `LICENSES/README.md` in the Hugging Face release has the terms for the recordings.

## Authors & Contributions

Adapter by Yupeng Tang ([@yupengtang](https://github.com/yupengtang)). EEGAgentBench is by Huyu Wu, Weining Weng, Yuchen Liu, Yiqiang Chen and Yang Gu.
