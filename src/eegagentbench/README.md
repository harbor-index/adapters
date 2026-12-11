# EEGAgentBench Adapter

## Overview

EEGAgentBench tests whether an LLM agent can analyze EEG recordings using a fixed set of signal tools. The agent never gets the raw signal. It calls the tools for numbers such as the signal power in each frequency band, or a list of short events like spikes, and then returns its answer as JSON in a fixed format.

This adapter covers four of the benchmark's six task types (T2, T4, T5 and T6), which give 846 Harbor tasks:

| Task | What the agent has to do | Data | Harbor tasks | Reward |
|---|---|---|---:|---|
| T2 | Say if a 2 s epoch is clean or has ocular or muscle artifact | EEGdenoiseNet | 300 | 1 if right, else 0 |
| T4 | Label a resting EEG as Alzheimer's, frontotemporal dementia or control | OpenNeuro ds004504 | 69 | 1 if right, else 0 |
| T5 | Find every seizure in a recording of 12 min to 4 h | CHB-MIT | 280 | Event-F1 of the record |
| T6 | Stage each 30 s epoch of a 5.7 to 23 h sleep recording | Sleep-EDFx | 197 | Macro-F1 of the night |

I left out T1 and T3. T1 is 38 knowledge questions with no recording and no tools, so there is nothing for the tool setup to do. T3 uses the Bonn dataset, whose licence allows only research and teaching use, so I didn't want to put it in a public dataset that anyone can run for any purpose.

## What is EEGAgentBench?

EEGAgentBench is from the Institute of Computing Technology, Chinese Academy of Sciences (paper: [arXiv 2609.31632](https://arxiv.org/abs/2609.31632), code: [528why/EEGAgentBenchmark](https://github.com/528why/EEGAgentBenchmark), data: [whhhy123/EEGAgentBenchmark](https://huggingface.co/datasets/whhhy123/EEGAgentBenchmark)). It has 1,072 instances built from six public EEG datasets. The agent gets ten deterministic tools: recording info, channel list, noise metrics, spectrum, band power, transient detection, temporal features, asymmetry, channel correlation and windowed features.

Scores are reported per task over the whole corpus. T2, T4 and T6 use Macro-F1. T5 uses an Event-F1 in the style of SzCORE, averaged over the 24 CHB-MIT subjects.

## Adapter Features

The recording is not in the agent's container. Each task has a second service, `eeg-tools`, that holds the task's recording and serves the benchmark's tools over MCP. The tool names, descriptions and argument schemas are copied from the upstream runtime, and the calls go through the upstream tool code. I compared the MCP replies with direct calls to that code on 14 calls covering all four tasks and they were identical.

There is one extra tool, `submit_final_answer`. Its arguments follow the task's output schema, as in the upstream native protocol, where the tools are passed to the model as API tools (more on this in Notes & Caveats). The server applies the same rules as the upstream loop in `runners/run_scenario.py`. An agent gets at most 999 tool calls. If the answer is empty, the server replies with the message upstream sends for an empty answer, up to two times. If the answer doesn't fit the schema, it replies with the upstream repair message, up to three times, and after that the last answer is kept. Once an answer has been accepted, further calls are refused.

`instruction.md` is the upstream system prompt and user prompt for the scenario, built with the upstream code. Before them I added a short note telling the agent to use the MCP tools and to submit with `submit_final_answer`.

The verifier runs in a separate container. Harbor collects the saved answer from `eeg-tools` after the agent finishes, and `tests/evaluate.py` scores it with the upstream evaluators. Each trial's `result.json` keeps the prediction, so `metric.py` can compute the official corpus-level scores for a whole job.

Recordings are downloaded when the `eeg-tools` image is built, from a pinned revision of the Hugging Face dataset. The download is checked against the file's size and sha256 and the build fails if they don't match.

The answer keys for this benchmark are public. Because of that, the agent's network is limited by default to its model API and `eeg-tools`.

For parity I added `eeg_native_agent.py`, a Harbor agent that runs the original EEGAgentBench agent: the upstream prompt, model client, action parser and turn loop. Only its tool calls go to `eeg-tools` instead of the local runtime. I tested it against a scripted model server and it sent exactly the same requests as `eeg-bench run` on one task of each type.

## Generated Task Structure

```
datasets/eegagentbench/
└── t5-c1-seizure-chb01-03/
    ├── task.toml                  # MCP server, artifact, network, timeouts
    ├── instruction.md
    ├── environment/
    │   ├── Dockerfile             # agent container, no recording
    │   ├── docker-compose.yaml
    │   ├── requirements.txt
    │   ├── scenario.jsonl         # public scenario, used by the parity agent
    │   ├── tools.yaml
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
        ├── test.sh, evaluate.py
        └── scenario.jsonl, answer_key.jsonl
```

The adapter code:

```
src/eegagentbench/
├── README.md, pyproject.toml, uv.lock
├── adapter_metadata.json, parity_experiment.json
├── run_eegagentbench.yaml
├── metric.py                  # official scores from Harbor jobs or upstream runs
├── parity_subset.py           # writes the parity split in upstream format
├── eeg_native_agent.py        # Harbor agent that runs the original agent
├── run_eeg_native_agent.py    # its runner inside the task container
└── src/eegagentbench/
    ├── adapter.py, main.py, signal_files.json
    └── task-template/
```

## Run Evaluation / Harness

Run these from the repository root after creating the tasks.

```bash
# oracle
harbor run -c src/eegagentbench/run_eegagentbench.yaml

# an MCP-capable agent
harbor run -p datasets/eegagentbench -a claude-code -m <model>

# the original agent, as used for parity (agent.yaml is an upstream agent config)
PYTHONPATH=src/eegagentbench harbor run -p datasets/eegagentbench-parity \
    -a eeg_native_agent:EegNativeAgent --agent-kwarg agent_config=agent.yaml

# official scores for a finished job
cd src/eegagentbench && uv run python metric.py ../../jobs/<job-dir>
```

The agent has to support MCP servers. The mean reward Harbor prints is not the score the paper reports. On T2 and T4 Harbor's mean is accuracy, and the paper uses Macro-F1 (F1 averaged over the classes). On T5 Harbor averages over records and the paper over subjects. On T6 the reward only counts the stages that occur (see Notes & Caveats). Use `metric.py` when you want numbers you can compare with the paper.

## Usage: Create Task Directories

```bash
cd src/eegagentbench
uv sync
uv run eegagentbench --output-dir ../../datasets/eegagentbench                  # all 846
uv run eegagentbench --output-dir ../../datasets/eegagentbench-parity --split parity
uv run eegagentbench --tasks T5 T6 --output-dir ../../datasets/eegagentbench-long
uv run eegagentbench --output-dir ../../datasets/eegagentbench --task-ids c1_seizure_chb01_03 t6-c3-sleep-sc-sc4001e0
uv run eegagentbench --output-dir ../../datasets/eegagentbench --agent-network public --overwrite   # see Notes & Caveats
```

On the first run the adapter downloads EEGAgentBench at commit `279601a3`. You can pass `--source-dir` to use a local checkout instead; the adapter checks that it is at that commit. Writing all 846 tasks takes about two minutes. Existing task directories are skipped unless you pass `--overwrite`. No recordings are downloaded at this step, since each `eeg-tools` image gets its own when it is built.

## Comparison with Original Benchmark (Parity)

Parity has not been run yet. My plan, to be confirmed with the Harbor team in the PR:

The tasks are the parity split, 87 of the 846 (10.3%), sampled within each correct-answer class so every class is covered: 30 T2 (10 per class), 9 T4 (3 per class), 28 T5 (14 with seizures and 14 without) and 20 T6. Both sides run the original EEGAgentBench agent with the same upstream agent config and model, DeepSeek 4.1 Flash unless the team prefers another. The original side runs `eeg-bench run` on the files from `parity_subset.py`. The Harbor side runs `eeg_native_agent.py`. On each side I'll first run 5 tasks as a sanity check, then run all 87 tasks three times. `metric.py` scores both sides with the official metric code, and I'll report the mean and sample SEM for each task.

Original side:

```bash
cd src/eegagentbench
uv run python parity_subset.py --out parity-upstream
eeg-bench run --scenario parity-upstream/scenarios/T5.jsonl --agent agent.yaml \
    --data-root <EEGAgentBenchmark data> --non-official
uv run python metric.py --upstream-runs <run dir>/runs.jsonl
```

Harbor side:

```bash
cd src/eegagentbench
uv run eegagentbench --output-dir ../../datasets/eegagentbench-parity --split parity
cd ../..
PYTHONPATH=src/eegagentbench harbor run -p datasets/eegagentbench-parity \
    -a eeg_native_agent:EegNativeAgent --agent-kwarg agent_config=agent.yaml
cd src/eegagentbench && uv run python metric.py ../../jobs/<job-dir>
```

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| eeg-native-agent | TBD | T2/T4/T6 Macro-F1, T5 Event-F1 | TBD | 87 | TBD | TBD |

## Notes & Caveats

T6 reward. Upstream computes the Macro-F1 of a night over all five sleep stages (Wake, N1, N2, N3 or deep sleep, and REM). In 19 of the 197 nights there is no N3 at all, so with that definition even the gold answer only gets 0.8. Here the reward is the Macro-F1 over the stages that appear in the gold or in the prediction, which is what scikit-learn does by default. With this the oracle gets 1.0 on every night. If all five stages appear in the gold labels or in the prediction, the reward equals the upstream value. That also covers a night with no N3 where the agent predicts some N3. The upstream value is still written to `reward.json` as `macro_f1_5_stages`. `metric.py` computes the official T6 score from the predictions, so the parity numbers use the upstream definition.

T5 reward. When a record has no seizure and the agent predicts none, upstream has no per-record Event-F1. It scores 1 here. `metric.py` computes the official T5 score from event counts per subject, so this choice does not change it.

Network. The allowlist needs an environment that can restrict the agent's network during the run. With Docker this needs nftables `fib` support in the kernel. Docker Desktop on WSL2 didn't have it, and Harbor then refuses to start the task. If that happens, create the tasks again with `--agent-network public --overwrite`. The agent can then reach the internet, including the public answer keys, so a run made this way can't rule out that the agent looked the answers up.

Prompt. The upstream runtime has two protocols. In the text protocol the tools are described in the system prompt and called with JSON blocks. In the native protocol they are passed as API tools, together with `submit_final_answer`. MCP is closest to the native protocol. I kept the upstream prompt as it is, including the part about JSON blocks, and the note in front of it tells the agent to use the MCP tools.

The upstream loop allows at most three tool calls per model turn. An MCP agent makes one call per request, so that limit doesn't apply here.

Timeouts. Upstream has no time limit. Here the agent gets 30 min for T2, 1 h for T4 and 3 h for T5 and T6. If the agent times out before submitting, the task is scored as an empty answer. An answer submitted before the timeout is scored as it is. `metric.py` does the same, and it skips trials that failed for other reasons.

When a model call keeps failing, upstream gives no answer and the instance is rerun. The parity agent exits with an error in that case. Harbor then scores the trial 0, but `metric.py` leaves it out, the way upstream would rerun it.

Size. All recordings together are 24.2 GB: 16.9 GB for T5, 5.1 GB for T6, 2.2 GB for T4 and under 1 MB for T2. The largest file is a 177 MB T5 recording.

What I tested. I ran the oracle on all 846 tasks one by one outside Docker, with the upstream code and data. All T2, T4 and T5 tasks scored 1.0. That run used the old T6 reward, so I scored the 197 T6 oracle answers again with the current verifier, and all of them got 1.0. I also ran the full Harbor path with Docker (image build, MCP, artifact collection, separate verifier) on 40 tasks of all four types with Harbor 0.27.0, including the 177 MB recording, and on one task of each type with Harbor 0.28.0. On 0.28.0 a wrong T2 label scored 0 and an all-Wake T6 hypnogram scored about 0.09. The `nop` agent scores 0.

## Installation / Prerequisites

You need Docker, Python 3.11 or newer, `uv`, and Harbor (`uv tool install harbor`). I tested with Harbor 0.27.0 and 0.28.0. Each task builds two images of about 530 MB each, and the tool image also holds that task's recording. Images of different tasks share these layers. Building needs access to huggingface.co, github.com and PyPI, and running a model needs its API key.

## Troubleshooting

"The execution phase network policy differs ... cannot change network policy after start": the environment can't apply the agent allowlist. Create the tasks again with `--agent-network public --overwrite`, or use an environment that supports it.

The `eeg-tools` build fails with "could not download ..." or "<path>: got N bytes, sha256 ...; expected ...": the recording couldn't be fetched from Hugging Face at the pinned revision, or the file was not the expected one. Retry the build.

"final_answer.json from the eeg-tools service was not found": the `eeg-tools` container stopped before Harbor collected the answer. Look at that container's log in the trial directory.

`harbor lint` reports every `docker-compose.yaml` as invalid: your Docker Compose is too old for the flags lint uses (`--no-env-resolution`). Compose 2.24 failed this way for me and 5.8.1 worked.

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

If you use these tasks, please also cite the source datasets: EEGdenoiseNet (CC0 1.0), OpenNeuro ds004504 (CC0 1.0), CHB-MIT (ODC Attribution 1.0) and Sleep-EDFx (ODC Attribution 1.0). The licence details are in `LICENSES/README.md` in the Hugging Face release.

## Authors & Contributions

Adapter by Yupeng Tang ([@yupengtang](https://github.com/yupengtang)). EEGAgentBench is by Huyu Wu, Weining Weng, Yuchen Liu, Yiqiang Chen and Yang Gu.
