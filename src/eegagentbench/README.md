# EEGAgentBench Adapter

## Overview

EEGAgentBench asks an agent to analyze EEG recordings with a fixed set of signal tools: classify a short epoch, find seizures in a long recording, or score a whole night of sleep. This adapter turns four of its six tasks into 846 Harbor tasks:

| Task | What the agent does | Data | Tasks | Reward per task |
|---|---|---|---:|---|
| T2 | Says whether a 2 s epoch is clean, ocular or muscle artifact | EEGdenoiseNet | 300 | 1 if correct, else 0 |
| T4 | Labels a resting EEG as Alzheimer's, frontotemporal dementia or control | OpenNeuro ds004504 | 69 | 1 if correct, else 0 |
| T5 | Lists every seizure in a 12 min to 4 h recording | CHB-MIT | 280 | Event-F1 of the record |
| T6 | Stages every 30 s epoch of a 6 to 23 h sleep recording | Sleep-EDFx | 197 | Macro-F1 of the record |

The two other tasks are left out. T1 (38 knowledge questions) has no recording and no tools. T3 (188 epochs) uses the Bonn dataset, whose terms allow research and teaching only and forbid commercial and military use.

## What is EEGAgentBench?

EEGAgentBench comes from the Institute of Computing Technology, Chinese Academy of Sciences ([paper](https://arxiv.org/abs/2609.31632), [code](https://github.com/528why/EEGAgentBenchmark), [data](https://huggingface.co/datasets/whhhy123/EEGAgentBenchmark)). It has 1,072 instances from six public datasets and ten deterministic EEG tools: recording info, channel list, noise metrics, spectrum, band power, transient detection, temporal features, asymmetry, channel correlation and windowed features. The agent never sees the signal itself. It calls the tools, then gives an answer in a fixed JSON schema.

The official scores are corpus-level: Macro-F1 for T2, T4 and T6, and SzCORE-style Event-F1 averaged over the 24 CHB-MIT subjects for T5. The best Overall score in the paper is 0.631, by GPT-5.6-sol.

## Adapter Features

The recording stays out of the agent's container. Each task has a second container, `eeg-tools`, that holds the recording and serves the benchmark's tools over MCP. Agents use these tools the same way the upstream runtime offers them to models: the same ten tools with the same names, descriptions and argument schemas, plus `submit_final_answer`, whose arguments must follow the task's output schema. Tool calls run through the upstream tool code. Over MCP the replies are byte for byte the same as calling that code directly. This was checked on 14 calls across all four tasks.

The `eeg-tools` server follows the rules of the upstream loop (`runners/run_scenario.py`): at most 999 tool calls, two nudges for an empty answer, and three repair messages for an answer that fails the schema, after which the last answer is kept. Once an answer is accepted, the task is over and further calls are refused.

The instruction is the upstream system prompt and user prompt for the scenario, built by the upstream code. Before them comes a short note: use the MCP tools, and submit through `submit_final_answer` instead of writing the JSON blocks that the upstream text protocol describes.

The grader runs in its own container. It reads the answer that `eeg-tools` saved, which Harbor collects after the agent is done, and scores it with the upstream evaluators. `result.json` keeps the prediction and the raw counts. `metric.py` turns a whole job into the official corpus-level numbers.

Each recording is downloaded when its `eeg-tools` image is built, from a pinned revision of the Hugging Face dataset, and checked against its size and sha256.

The upstream answer keys are public, so by default the agent may only reach its model API (Harbor adds it) and `eeg-tools`. Upstream agents can't reach anything but the tools either.

For parity, `eeg_native_agent.py` runs the original agent inside Harbor: the upstream prompt, model client, action parser and turn loop, with only the tool calls sent to `eeg-tools`. Against a scripted model server, it sends the same requests, byte for byte, as `eeg-bench run` does on the original side. This was checked on one task of each type.

## Generated Task Structure

```
datasets/eegagentbench/
└── t5-c1-seizure-chb01-03/
    ├── task.toml                  # MCP server, artifact, network policy, timeouts
    ├── instruction.md             # note + upstream system and user prompt
    ├── environment/
    │   ├── Dockerfile             # agent container: no recording
    │   ├── docker-compose.yaml
    │   ├── requirements.txt
    │   ├── scenario.jsonl         # public scenario, read by the parity agent
    │   ├── tools.yaml
    │   └── eeg-tools/             # tool container
    │       ├── Dockerfile
    │       ├── server.py          # MCP server around the upstream tools
    │       ├── fetch_signal.py    # downloads and checks the recording
    │       ├── signal.json        # path, revision, size, sha256
    │       ├── scenario.jsonl, runtime.jsonl, tools.yaml, requirements.txt
    ├── solution/
    │   ├── solve.sh, oracle.py    # submits the gold answer through MCP
    │   └── oracle_answer.json
    └── tests/
        ├── test.sh, evaluate.py   # upstream evaluators
        └── scenario.jsonl, answer_key.jsonl
```

Adapter code:

```
src/eegagentbench/
├── README.md, pyproject.toml, uv.lock
├── adapter_metadata.json, parity_experiment.json
├── run_eegagentbench.yaml
├── metric.py                     # official metrics from Harbor jobs or upstream runs
├── parity_subset.py              # the parity split in upstream format
├── eeg_native_agent.py           # Harbor agent that runs the original agent
├── run_eeg_native_agent.py       # its runner, copied into the task container
└── src/eegagentbench/
    ├── adapter.py, main.py, signal_files.json
    └── task-template/
```

## Run Evaluation / Harness

Once the dataset is in the registry:

```bash
harbor run -d eegagentbench/eegagentbench -a claude-code -m <model>
```

From a local checkout, after creating the tasks:

```bash
# oracle
harbor run -c src/eegagentbench/run_eegagentbench.yaml

# any MCP-capable agent
harbor run -p datasets/eegagentbench -a claude-code -m <model>

# the original agent (used for parity); agent.yaml is an upstream agent config
PYTHONPATH=src/eegagentbench harbor run -p datasets/eegagentbench-parity \
    -a eeg_native_agent:EegNativeAgent --agent-kwarg agent_config=agent.yaml

# official corpus-level metrics for a job
cd src/eegagentbench && uv run python metric.py ../../jobs/<job-dir>
```

The agent needs an MCP-capable harness. The mean Harbor reward of a job is accuracy for T2 and T4, not the official Macro-F1, and the record mean of Event-F1 for T5, not the subject average. Use `metric.py` for numbers that can be compared with the paper.

## Usage: Create Task Directories

```bash
cd src/eegagentbench
uv sync
uv run eegagentbench --output-dir ../../datasets/eegagentbench                  # all 846
uv run eegagentbench --output-dir ../../datasets/eegagentbench-parity --split parity
uv run eegagentbench --tasks T5 T6 --output-dir ../../datasets/eegagentbench-long
uv run eegagentbench --task-ids c1_seizure_chb01_03 t6-c3-sleep-sc-sc4001e0
uv run eegagentbench --agent-network public                                     # see Notes
```

The adapter downloads EEGAgentBench at commit `279601a3` the first time, or uses `--source-dir` after checking its commit. Generating all 846 tasks took about two minutes here. It does not download recordings: each `eeg-tools` image fetches its own when it is built.

## Comparison with Original Benchmark (Parity)

Parity has not been run yet. The plan, still to be agreed with the Harbor team:

- Tasks: the parity split, 87 tasks (about 10 percent), balanced by gold class: 30 T2, 9 T4, 28 T5 (14 with seizures), 20 T6.
- Agent: the original EEGAgentBench agent on both sides, with the same upstream agent config and model. Original side: `eeg-bench run` on `parity_subset.py` output. Harbor side: `eeg_native_agent.py`.
- At least two runs per side, scored for both sides by `metric.py`, which uses the official metric code.
- Separately, a standard Harbor agent (for example Claude Code) on the same split, to show the tasks work with MCP agents.

```bash
uv run python parity_subset.py --out parity-upstream
eeg-bench run --scenario parity-upstream/scenarios/T5.jsonl --agent agent.yaml \
    --data-root <EEGAgentBenchmark data> --non-official
uv run python metric.py --upstream-runs <run dir>/runs.jsonl
```

| Agent | Model | Metric | Number of Runs | Dataset Size | Original Benchmark Performance | Harbor Adapter Performance |
|-------|-------|--------|----------------|--------------|--------------------------------|----------------------------|
| eeg-native-agent | TBD | T2/T4/T6 Macro-F1, T5 Event-F1 | TBD | 87 | TBD | TBD |

## Notes & Caveats

The oracle submits the gold answer through `eeg-tools`. It scores 1.0 on every T2, T4 and T5 task. On T6 it scores the most a record allows: 1.0 on 178 records and 0.8 on 19. The official Macro-F1 averages over all five sleep stages, and in those 19 nights one stage (N3) never occurs, so that stage's F1 is 0 even for a perfect answer. The reward keeps the official definition, so the mean T6 reward of a job equals the official T6 score.

On T5, a record with no seizure and no predicted seizure has no Event-F1 upstream. It scores 1 here. The official subject-averaged score does not use per-record F1, so `metric.py` is unaffected.

The agent network allowlist needs an environment that can restrict the agent phase. Docker needs a kernel with nftables `fib` support. Docker Desktop on WSL2 did not have it, and Harbor then refuses to start the task. In that case create the tasks with `--agent-network public`. The agent can then search the web, and so it can also find the public answer keys.

The upstream runtime has two protocols. In the text protocol, tools are described in the system prompt and called with JSON blocks. In the native protocol, they are passed as API tools together with `submit_final_answer`. MCP matches the native protocol. The prompt is kept as upstream wrote it, including its description of the JSON blocks, and the short note before it says to use the MCP tools instead.

The upstream loop runs at most three tool calls per model turn. An MCP agent makes one call per request, so this limit does not apply.

Upstream has no time limit. The agent timeouts here are 30 min for T2, 1 h for T4 and 3 h for T5 and T6. An agent that times out has submitted nothing and scores like an empty answer. `metric.py` scores it the same way, and leaves out trials that failed for any other reason.

Upstream gives no answer if a model call fails for good, and reruns the instance. The parity agent exits with an error in that case, so the trial fails instead of scoring 0.

All recordings together are 24.2 GB: 16.9 GB for T5, 5.1 GB for T6, 2.2 GB for T4 and under 1 MB for T2. The largest single file is a 177 MB T5 recording.

## Installation / Prerequisites

You need Docker, Python 3.11 or newer, `uv`, and Harbor (`uv tool install harbor`; tested with 0.27.0). Each task builds two images, both about 530 MB, and the tool image also holds the task's recording. Images of different tasks share these layers. Building needs access to huggingface.co, and running an agent needs its API key.

## Troubleshooting

"The execution phase network policy differs ... cannot change network policy after start" means the environment cannot apply the agent allowlist. Create the tasks with `--agent-network public`, or use an environment that supports it.

If an `eeg-tools` image fails while building with "size or sha256 mismatch" or "could not download", the recording could not be fetched from Hugging Face at the pinned revision. Retry the build. The check is there so that a wrong file never reaches an agent.

"final_answer.json from the eeg-tools service was not found" means the eeg-tools container stopped before Harbor collected its answer. Check that container's log in the trial directory.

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

Please also cite the datasets the tasks come from: EEGdenoiseNet (CC0 1.0), OpenNeuro ds004504 (CC0 1.0), CHB-MIT (ODC Attribution 1.0) and Sleep-EDFx (ODC Attribution 1.0). See `LICENSES/README.md` in the Hugging Face release.

## Authors & Contributions

Adapter by Yupeng Tang ([@yupengtang](https://github.com/yupengtang)). EEGAgentBench is by Huyu Wu, Weining Weng, Yuchen Liu, Yiqiang Chen and Yang Gu.
