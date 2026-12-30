# LOCA-bench → Harbor Adapter

## Overview

LOCA-bench tests whether language agents can still finish a job when the information they must read grows very large. Each task gives the agent a workspace and a set of simulated apps (email, Canvas, a shop, spreadsheets, databases), and asks for a concrete result such as a filled-in table, sent emails or updated records.

- **Size:** 75 tasks, which is 15 task types × 5 seeds (42, 123, 456, 789, 2024) at the benchmark's largest setting, 256k tokens. No task is left out.
- **Source:** [hkust-nlp/LOCA-bench](https://github.com/hkust-nlp/LOCA-bench) at commit `8b6fac49d9edd92922593e703b74ea255357c3ec`, MIT license. [Paper](https://arxiv.org/abs/2602.07962).
- **Prompts:** the original task text, unchanged.
- **Changes:** two small patches to upstream code, one to a grader and one to a data generator. Both are described under [Notes & Caveats](#notes--caveats).

## What is LOCA-bench?

LOCA-bench measures long-context ability in agents rather than in single prompts. The task stays the same while the amount of data in the environment is scaled up, so the context the agent has to handle can be set from 8k to 256k tokens. It is aimed at people who build or compare agents and context-management methods.

Every task is scored 1 or 0 by a rule-based check of the final state of the apps and files. No model is used for grading. The benchmark score is the share of tasks passed.

## Adapter Features

- **Original data and graders.** Tasks are generated and scored by LOCA-bench's own code at a pinned commit. The adapter does not reimplement either.
- **Three containers per task.**
  - `main` runs the agent and its workspace tools (files, Excel, Python, terminal, PDF, memory).
  - `loca-services` generates the data at start-up and serves the simulated apps over HTTP.
  - A separate grading container receives the final state after the agent stops.
- **Answers kept out of reach.** The expected results stay in `loca-services`, and the apps run as a user that cannot read them.
- **Tools over MCP.** Any Harbor agent with MCP support can use them. Each task offers the same servers as the original.
- **Reference solutions for all 15 task types.** They work through the same app interfaces as the agent, plus the workspace.
- **Generation errors stop the task.** LOCA-bench hides them and can continue with an empty task.
- **Pinned versions.** Python and npm packages are fixed to versions available on the source commit's date.
- **Agent:** the parity experiment uses Harbor's standard `claude-code` agent. The adapter adds no custom agent.

## Generated Task Structure

```
loca-bench/
├── loca-bench-canvas-arrange-exam-256k-s42/
│   ├── task.toml                     # Settings and MCP servers
│   ├── instruction.md                # Original prompt
│   ├── environment/
│   │   ├── Dockerfile                # Agent container and workspace tools
│   │   ├── docker-compose.yaml       # Adds the loca-services container
│   │   ├── requirements.txt
│   │   └── loca-services/            # Data generation and simulated apps
│   │       ├── Dockerfile
│   │       ├── serve.py
│   │       ├── task_config.json      # Task type, seed and size
│   │       ├── requirements.txt
│   │       └── patches/
│   ├── solution/
│   │   ├── solve.sh
│   │   ├── solve.py                  # Reference solution for this task type
│   │   └── apps.py                   # Small client for the simulated apps
│   └── tests/
│       ├── Dockerfile                # Grading container
│       ├── test.sh
│       ├── grade.py                  # Calls LOCA-bench's own grader
│       ├── task_config.json
│       ├── requirements.txt
│       └── patches/
└── ...
```

Task names follow `loca-bench-<task type>-<size>-s<seed>`.

Adapter code:

```
src/loca-bench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── pyproject.toml
├── run_loca-bench.yaml               # Reference solutions
├── run_loca-bench_parity.yaml        # Harbor side of the parity experiment
├── parity/                           # Original side of the parity experiment
│   ├── Dockerfile
│   ├── requirements.txt
│   ├── claude-code-parity.patch
│   └── run_original.py
└── src/loca_bench/
    ├── adapter.py
    ├── main.py
    └── task-template/
```

## Run Evaluation / Harness

### From the registry

```bash
# Reference solutions
harbor run -d hkust-nlp/loca-bench

# Your agent and model
harbor run -d hkust-nlp/loca-bench -a <agent> -m "<model>"

# The 8-task parity subset
harbor run -d hkust-nlp/loca-bench@parity -a <agent> -m "<model>"
```

### From local task directories

Create the tasks first (see [Usage](#usage-create-task-directories)), then run from the repository root:

```bash
harbor run -c src/loca-bench/run_loca-bench.yaml
harbor run -p datasets/loca-bench -a <agent> -m "<model>"
```

### A single task

```bash
harbor trial start -p datasets/loca-bench/loca-bench-canvas-arrange-exam-256k-s42 -a <agent> -m "<model>"
```

### Slow tool start-up with Claude Code

Claude Code can send its first message before every tool server has connected. To make it wait, and to list all tools up front, pass:

```bash
--ae CLAUDE_CODE_MCP_STARTUP_WAIT_MS=120000 --ae MCP_TIMEOUT=120000 --ae ENABLE_TOOL_SEARCH=false
```

## Usage: Create Task Directories

```bash
cd src/loca-bench
uv run loca-bench --output-dir ../../datasets/loca-bench
```

| Flag | Meaning |
|---|---|
| `--output-dir` | Where to write the tasks |
| `--limit` | Only the first N tasks |
| `--overwrite` | Replace existing tasks |
| `--task-ids` | Only these task IDs |
| `--context-size` | `8k` to `256k`. Default `256k`, the only size validated here |
| `--split` | `full` (75 tasks, default) or `parity` (8 tasks) |
| `--repo-dir` | Use an existing LOCA-bench checkout instead of cloning |

## Comparison with Original Benchmark (Parity)

[TODO: fill in after the runs. Report mean ± sample SEM.]

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| claude-code@2.1.352 | [TODO] | Accuracy | [TODO] | 8 (10.7%) | [TODO] | [TODO] |

Links: [original benchmark](https://github.com/hkust-nlp/LOCA-bench), [adapter PR](https://github.com/harbor-index/adapters/pull/174), [TODO: dataset PR], [TODO: parity PR].

**Subset.** Parity ran on 8 of the 75 tasks to limit cost: seed 42 of `academic-warning`, `apply-phd-email`, `canvas-arrange-exam`, `filter-low-selling-products`, `nhl-b2b-analysis`, `payable-invoice-checker`, `set-conf-cr-ddl` and `update-material-inventory`. Together they use every simulated app and every workspace tool. They were chosen before any model was run.

**What is the same on both sides.** Claude Code version and installer, model, prompt, tools, automatic compaction at 80%, tool start-up settings, the two-hour limit, and the grader patch.

**Changes to the original runner** (`parity/claude-code-parity.patch`). It uses the Claude Code version above instead of the one bundled with its SDK, Claude Code's default system prompt instead of an empty one, and a two-hour limit instead of none.

The first message and tool list were captured on both sides for all 8 tasks and compared. They match, apart from the points below.

**Known differences.** File paths; and the original runner starts Claude Code through its SDK, where background commands may run 30 minutes by default instead of 10. In the original setup the expected results sit on the same disk as the agent's workspace, so an agent could in principle open them. [TODO: say what the logs of the original runs showed.]

**Reproduce the original side** (from `src/loca-bench`):

```bash
docker build -f parity/Dockerfile -t loca-bench-original .
docker run --rm -e ANTHROPIC_API_KEY -e ANTHROPIC_BASE_URL \
  -v "$PWD/parity-results:/results" loca-bench-original --model <model> --run run1
```

The score is in `parity-results/run1/parity_summary.json`. Repeat with `run2` and `run3`.

**Reproduce the Harbor side:**

```bash
cd src/loca-bench
uv run loca-bench --split parity --output-dir ../../datasets/loca-bench-parity
cd ../..
harbor run -c src/loca-bench/run_loca-bench_parity.yaml   # repeat 3 times
```

**Reading the scores.** Each run's score is the share of the 8 tasks passed. A task that reaches the time limit is graded as it stands on both sides. A task with no result counts as 0.

## Notes & Caveats

**Changes to upstream code**

1. *Grader of `update-material-inventory`.* The original grader reads only the first 10 products, but this task has 12 at 256k, so no answer can pass. The patch reads all of them. It affects 5 of the 75 tasks. Sizes up to 128k have at most 8 products and are not affected.
2. *Data generator of `ab-testing`.* The original needs an estimated 11 GB of memory to create 60 million rows. If it runs out, the error is hidden and the task is left empty. It also rewrites its whole table index after each of the 5,000 tables, which gets slower and slower. The patch stores the rows compactly (about 490 MB at peak) and writes the index once. Its output matched the original in a 400-scenario comparison, apart from creation times.

Because of the first patch, results here are not directly comparable with published 256k scores.

**Running the tasks**

- `ab-testing` takes about 20 minutes to start because it generates 60 million rows. Most other tasks start in seconds.
- Data is generated at start-up because some tasks depend on today's date. In `canvas-list-test` a few deadlines can shift by a day with the start hour, and the expected answers shift with them. In `woocommerce-new-welcome`, a run that crosses midnight UTC can make the oldest valid orders look too old.

**Upstream behavior left as it is**

- `canvas-arrange-exam`: the memory file is not in the format the memory server expects, so reading it through that tool fails. The grader accepts partial text matches in most columns. Course names with a hyphen are cut at the hyphen in some source data.
- `apply-phd-email`: the memory tool points to a file that does not exist. The details are in the workspace's memory folder.
- Shop products have a `product_type` label that hints at the answer.
- `ab-testing`: the prompt and the expected answer define the overall rate slightly differently. The gap is within the grader's tolerance.
- `payable-invoice-checker`: a column description it asks for is already set.

**Validation**

- Reference solutions pass on all 75 tasks. An agent that does nothing scores 0 on every task type.

## Installation / Prerequisites

- Docker, installed and running
- [Harbor](https://github.com/harbor-framework/harbor)
- [uv](https://docs.astral.sh/uv/) and git
- An API key for the model you want to test
- Per task: 2 CPUs, 4 GB of memory, 10 GB of disk

```bash
cd src/loca-bench
uv sync
```

LOCA-bench itself is downloaded automatically.

## Troubleshooting

- **A task stays at "starting" for a long time.** This is normal for `ab-testing`. For other tasks, check the `loca-services` container's log.
- **The task stops before the agent starts.** Data generation failed. The error is in the `loca-services` log.
- **The agent says a tool is missing.** The tool server had not connected yet. See the start-up settings under [Run Evaluation](#run-evaluation--harness).
- **An interrupted run left containers behind.** Find them with `docker ps` and remove them, or run `docker compose down` for that project.

## Citation

```bibtex
@article{zeng2026loca,
  title={LOCA-bench: Benchmarking Language Agents Under Controllable and Extreme Context Growth},
  author={Zeng, Weihao and Huang, Yuzhen and He, Junxian},
  journal={arXiv preprint arXiv:2602.07962},
  year={2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by [Abhishek Dharmaratnakar](mailto:abhid95@gmail.com).

Please report problems and suggest changes through issues and pull requests in the [Harbor adapters repository](https://github.com/harbor-index/adapters).

## Acknowledgement

[TODO: complete after the parity runs, depending on whose API key paid for them.]
