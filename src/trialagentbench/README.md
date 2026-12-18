# TrialAgentBench → Harbor Adapter

**Status: work in progress.** TrialEval, the trial-analysis half of the benchmark, is adapted, and
the oracle and a no-op agent have been run on all 84 tasks. Parity has not been run, the dataset
is not registered and TrialDev is not adapted.

## Overview

This adapter converts **TrialEval**, the trial-analysis half of
[TrialAgentBench](https://github.com/BradSegal/TrialAgentBench), into Harbor tasks.

- **Task type:** statistical analysis of one simulated clinical trial. The agent reads the study
  documents and raw data, saves an analysis script that reports an estimate and a 95% interval
  for each requested result, and writes a short report.
- **Size:** 84 tasks, the TrialEval tasks of upstream's headline panel, all in the raw-record
  evidence view (C5). TrialEval has 420 tasks in all: the same 84 trials under five evidence
  views. The other 336 are not generated. They show the trials with reduced evidence, and two of
  the views add a plan target that this adapter's grader does not score.
- **Provenance:** TrialAgentBench v1.2.0 (commit `1a0ce5e343a1937566d7de3d1472c1945b333655`,
  Apache-2.0) and its dataset
  [`BradSegal/TrialAgentBench`](https://huggingface.co/datasets/BradSegal/TrialAgentBench/) at
  revision `v1.1.1` (CC BY 4.0).
- **Not adapted:** TrialDev, the drug-development half (128 headline tasks).

Staging, replay and scoring are done by upstream's own code at the pinned commit. The adapter
adds the packaging, a stand-in for the `docker` command that upstream's code session calls, and
a reward.

## What is TrialAgentBench?

TrialAgentBench evaluates AI agents on clinical-trial analysis (TrialEval) and on long-horizon
drug-development decisions (TrialDev). In TrialEval the agent acts as the trial statistician: it
has to work out the right analysis from a protocol, a data specification and raw records that
contain declared data-integrity defects. An answer is not graded on the one dataset the agent
saw. Its saved script is rerun unchanged on 30 fresh datasets drawn from the same
data-generating process, and each result is compared with the true effect.

Upstream's headline number is the replay regret against its scripted reference analysis, in
US$ millions. Its secondary number is the normalised absolute error (`nae`): `|estimate − truth|`
divided by the sampling standard deviation of the reference analysis, averaged over the replays.
Lower is better for both.

## Adapter Features

- **Upstream code, pinned.** The participant files are staged by upstream's
  `stage_participant_evidence`, the prompt is upstream's system prompt with five tool-loop
  passages reworded for a shell ([Prompt changes](#prompt-changes)), and the score comes from
  upstream's `replay_answer_v1` and `score_replays_v1`. Data downloads are pinned to the data
  commit, and the task images fetch the upstream source archive and the replay bank by SHA-256.
- **Agent environment.** Upstream's executor image (Python and R with locked packages), built in
  the task's Dockerfile, with the task's files in `/workspace` and a `check-analysis` command
  that wraps upstream's `check_analysis` tool: it reruns the saved script twice in fresh sessions
  and says whether the result reproduces. The agent can reach `api.anthropic.com` and
  `api.openai.com` only (`--allow-agent-host` adds a host).
- **Separate verifier.** Grading runs in its own container (`environment_mode = "separate"`),
  built from the same executor image plus this task's 30 replay datasets. It has no network.
  Only `/workspace/scratch` and `/workspace/response.json` cross from the agent.
- **No nested Docker.** Upstream runs analysis code with `docker run`, which a task container
  cannot do. Both images carry a stand-in for the `docker` command (`docker.py`) that answers
  upstream's `run`, `exec`, `inspect` and `rm` calls by starting the same worker inside the
  container as an unprivileged user. Upstream's session class runs unmodified on top of it.
- **Grader isolation.** Replayed code runs as a user that cannot read the replay bank, the
  grading key or the verifier's files, and what the agent hands in is treated as hostile input.
- **Oracle.** `solution/analysis.py` estimates nothing. It recognises the dataset it was started
  on by a digest of the data files and reports the reference analysis's own answer for it, so it
  reproduces the reference's error through the full pipeline.
- **Parity agent** (`trialagentbench-parity-agent`: `src/trialagentbench/parity_agent.py` and
  `parity/runner.py`). It does not port upstream's agent loop, it runs it: upstream's `run_agent`
  is called inside the task container with the flags upstream's own campaign uses, so the model
  gets upstream's untranslated prompt, tools and limits. The task's unchanged verifier grades
  what the loop saved.

## Generated Task Structure

```
trialagentbench/
└── te_00308176a841402eeb08/
    ├── task.toml                 # limits, network policy, separate verifier, handoff artifacts
    ├── instruction.md            # translated system prompt, then the study documents
    ├── environment/
    │   ├── Dockerfile            # executor image + workspace + check-analysis
    │   ├── docker.py             # stand-in for the docker command
    │   ├── check_analysis.py
    │   ├── prune_upstream.py     # run at build: keeps only the upstream modules the image needs
    │   ├── task.json             # target ids and the evidence inventory
    │   └── workspace/            # documents, raw data, reporting interface
    ├── solution/
    │   ├── solve.sh
    │   ├── analysis.py           # the oracle script
    │   └── report.md
    └── tests/
        ├── Dockerfile            # executor image + upstream scorer + this task's replay bank
        ├── docker.py
        ├── test.sh
        ├── verify.py             # submission check, reproduction gate, 30 replays, score
        ├── reward.py
        ├── task_config.json
        ├── grading_key_record.json
        └── participant/          # pristine participant files for the fresh runs
```

The agent's deliverables are `/workspace/scratch/analysis.py` (or `analysis.R`) and
`/workspace/response.json` (`{"content": "<Markdown report>"}`). Each task allows the agent
3,600 s, 2 CPUs and 4,096 MB of memory. The 84 tasks take about 155 MB, and a verifier image
downloads its replay archive when it is built.

## Run Evaluation / Harness

### Running with Datasets Registry

Not available yet: the dataset is registered after parity.

### Using Job Configurations

```bash
# From the adapters repository root, after generating the tasks (see Usage)
harbor run -c src/trialagentbench/run_trialagentbench.yaml        # oracle
harbor run -p datasets/trialagentbench -a nop -n 1                # scores 0

# Any agent on the generated dataset
harbor run -p datasets/trialagentbench -a <agent> -m "<model>" -n 1
```

A verification reruns the saved script on the original data and on 30 replay datasets, so keep
concurrency low on a small machine.

### Running Individual Trial

```bash
harbor run -p datasets/trialagentbench/te_00308176a841402eeb08 -a oracle
```

### Reward and metrics

`/logs/verifier/reward.json` holds:

| Key | Meaning |
| --- | --- |
| `reward` | `min(1, e_ref / E)` if a response was submitted, the script reproduced its answer on the original data and answered all 30 replays; otherwise 0. `E` is the script's normalised absolute error. **Provisional**, see Notes & Caveats |
| `nae` | Upstream's normalised absolute error for the task, with a missing answer imputed |
| `e_ref` | The reference analysis's error over the replays it answered |
| `no_effect_error` | The error of always reporting no effect |
| `serious_miss` | 1 if `nae` exceeds the reference's by 0.5 or more (upstream's definition) |
| `answered_share`, `reproduced`, `submitted` | Share of replays with a usable answer; reproduction on the original data; a valid `response.json` |
| `regret_musd`, `interval_coverage` | Upstream's replay regret (US$M) and interval coverage |

`reward.txt` holds the reward alone, and per-replay outcomes are in `details.json`.

## Usage: Create Task Directories

```bash
cd src/trialagentbench
uv run trialagentbench --output-dir ../../datasets/trialagentbench
```

This downloads about 6 MB of index files and one replay archive per task from the pinned data
commit. `uv` installs upstream's packages from the pinned commit into a separate environment,
because upstream's package is also named `trialagentbench`.

| Flag | Meaning |
| --- | --- |
| `--output-dir` | Where to write the tasks |
| `--split {headline,parity}` | The 84 headline tasks (default) or the nine parity tasks |
| `--task-ids`, `--limit` | Select tasks |
| `--overwrite` | Replace task directories that exist (they are kept otherwise) |
| `--participant-dir` | Also write each task's slice of the participant release, which the parity agent uploads |

## Comparison with Original Benchmark (Parity)

**Parity has not been run. No model has been called and the table is empty.**

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| trialagentbench-parity-agent@1.0.0 | pending | mean normalised absolute error (lower is better) | 0 | 9 of 84 | pending | pending |
| trialagentbench-parity-agent@1.0.0 | pending | mean reward (adapter-defined, provisional; higher is better) | 0 | 9 of 84 | pending | pending |

The original benchmark is
[BradSegal/TrialAgentBench](https://github.com/BradSegal/TrialAgentBench/tree/1a0ce5e343a1937566d7de3d1472c1945b333655)
at the pinned commit. The dataset pull request and the parity upload follow the parity runs.

### Plan

TrialAgentBench drives a model with its own tool-calling loop, not with a CLI agent, so the plan
uses a matched custom agent (Scenario 3 of the adapter guide).

- **Harbor side:** `trialagentbench-parity-agent` runs upstream's `run_agent` loop inside the
  task container.
- **Original side:** upstream's own runner (`trialagentbench run trialeval`) at the same commit,
  started with the same flags from a small kit in a fork of the benchmark. The fork is not
  public yet and will be linked here before the runs.
- **Same conditions:** 50 turns, 3,600 s per task, `--max-tokens 32768`, temperature not sent,
  90 s request timeout, 5 provider attempts, one task at a time. Both sides are scored by the
  task's own `tests/verify.py`.
- **Subset:** `--split parity` is nine of the 84 tasks (10.7%). The 84 tasks are 21 design cells
  of four. The subset takes one task from the first cell of each of the seven design families,
  then two more cells so that all four effect measures are in it, and within a cell the task
  whose effect state (favourable, near null, unfavourable) had been taken least often. Nothing
  is drawn at random; the rule is in the comment above `PARITY_TASK_IDS` in `adapter.py`.
- **Runs:** three per side on one dated model, reported as mean ± sample SEM over runs. An
  attempt that ends for an infrastructure reason (provider unavailable, evaluator error,
  cancelled) is rerun on both sides, not averaged.
- **Standard agent:** because the parity agent is custom, one standard CLI agent is also run on
  the nine tasks on the Harbor side.

Parity does not cover the translated prompt. The parity agent sends upstream's untranslated
prompt, while an ordinary Harbor agent gets `instruction.md`, in which five passages are
reworded and the 50-turn budget becomes 60 minutes. That path is covered by the oracle and the
standard-agent run only.

### Reproduction

```bash
# The nine parity tasks and their participant slices, from the adapters repository root
uv run --project src/trialagentbench trialagentbench --split parity \
  --output-dir datasets/trialagentbench-parity --participant-dir parity-participant

# The endpoint, the same on both sides
export TRIALAGENTBENCH_PROVIDER_BASE_URL=https://<gateway>/v1
export TRIALAGENTBENCH_PROVIDER_API_KEY=<key>
export TRIALAGENTBENCH_PROVIDER_MODEL=<dated model id>
export TRIALAGENTBENCH_PARITY_PARTICIPANT_DIR=$PWD/parity-participant

# Harbor side, run 1 of 3
PYTHONPATH=src/trialagentbench/src harbor run -c src/trialagentbench/trialagentbench-parity.yaml \
  --job-name parity-harbor-run-1 --ak repetition=1 --allow-agent-host <gateway host>

# Original side, run 1 of 3, from the fork of BradSegal/TrialAgentBench at the pinned commit
uv run python -I harbor_parity/run_original.py --run 1 \
  --dataset <adapters>/datasets/trialagentbench-parity \
  --release $DATA/full --replay-bank $DATA/replay-bank --output parity-runs
```

### Checks run so far

None of these called a model. All ran on the tasks this adapter generates, with Harbor 0.27.0
and local Docker on arm64.

| Check | Result |
| --- | --- |
| Oracle, 84 tasks | 84/84 at reward 1.0, 0 exceptions; mean `nae` 0.9007 against the reference's 0.9010 |
| No-op agent, 84 tasks | 84/84 at reward 0.0, 0 exceptions |
| A script that reports "no effect" for every result, 84 tasks | mean reward 0.780; 1.0 on 43 tasks |
| Upstream's scripted analyst, 14 tasks | mean reward 0.773 (7 tasks at 1.0, 3 at 0.0) |
| Both parity sides with a scripted stand-in for the model, 2 tasks | the same ten reward values on both sides |

The agents of the last three rows are development tools and are not part of this adapter. An
earlier build of the adapter gave the same reward file for every task in an oracle run on
x86_64.

## Notes & Caveats

- **The reward is provisional.** Upstream has no single 0-to-1 score. The reward here is 1 when
  the script's error is no larger than the reference analysis's, and the ratio of the two errors
  otherwise. It has a high floor: a script that reports "no effect" for every result scores 1.0
  on 43 of the 84 tasks and 0.78 on average, because on those tasks the reference is no closer
  to the truth than "no effect" is. Use `nae` and `regret_musd`, upstream's own numbers, to
  compare with upstream.
- **The benchmark's name is visible to the agent.** Upstream's own files carry it: a helper
  named `read_trialagentbench_parquet` and a heading in the prompt, and the installed Python and
  R packages. The adapter's `/opt/trialagentbench` folder and the task id in `task.json` carry
  it too. Removing upstream's would change the prompt on one side of parity. No generated task
  file holds upstream's canary string; one upstream module installed in the agent image does.
- **Missing answers.** Upstream imputes a missing answer with the larger of the no-effect error
  and the worst error any model made on the task. Model answers are not in the public release,
  so the adapter uses the worst of the release's fixed analyses instead. `nae` therefore equals
  upstream's number only for an answer with `answered_share` 1. Parity is not affected, because
  both sides use the same value.
- **Scoring code in the agent image.** `check-analysis` and the parity runner import parts of
  upstream's package, so the agent image keeps the upstream modules they reach (148 Python
  files, found by following imports), and some of them are scoring code. No data comes with
  them: the grading key and the replay bank are in the verifier image only.
- **Network.** The instruction keeps upstream's words that each run of the saved script has no
  network. That holds for the graded reruns. In the agent's own container, a script the agent
  starts can reach the allow-listed hosts.
- **Session limits.** Of Docker's per-session limits only the process count and the file size
  apply to the analysis worker. Memory and CPU are the task container's.
- **Grader faults.** If the grader itself fails, the trial keeps reward 0 and `grader_fault.txt`
  in the verifier's log folder says why, which tells it from an answer that scored 0.
- **Oracle.** Where the reference analysis gave no report on a replay, the oracle reports the
  mean of its reports on the task's other replays.
- **Platform.** Upstream certifies its executor on x86_64 only, and the runs listed above were
  on arm64. Upstream's own grader, which the original side of parity uses as a cross-check, runs
  on Linux only and has not been run yet.

### Prompt changes

`translate_system_prompt` in `adapter.py` changes five passages of upstream's TrialEval system
prompt and fails if one of them does not occur exactly once. Everything else in `instruction.md`
is upstream's text: the system prompt, then upstream's first user message (the study documents).

| # | Upstream passage | In `instruction.md` | Why |
| --- | --- | --- | --- |
| 1 | "in a persistent session started in the task workspace, with no network; each execution may use" | "from a shell in the task workspace, /workspace; each run of your saved script has no network and may use" | There is no tool session |
| 2 | "R file connections do not persist across executions; … rerun setup from the timed-out call." | removed | Describes the persistent R tool session |
| 3 | "Submit the Markdown report with submit_response, or save it in scratch/ and call submit_response_file. …" | Run `check-analysis` before submitting; keep `scratch/` within upstream's limits (10,000 files and folders, 2,048 MiB, no links or special files); submit by writing `/workspace/response.json` | The tools become a command and a file |
| 4 | "You have 50 turns total. … you cannot run code or modify files then." | "You have 60 minutes of agent time in total. Save your analysis script, run check-analysis and write /workspace/response.json before it runs out." | The turn budget becomes a time limit |
| 5 | "The task ends if an interactive execution exceeds the memory limit or the turns or agent time run out; … so print compact summaries." | "The task ends when the agent time runs out; a report not yet submitted is then recorded as missing." | Drops the tool loop's time accounting |

## Installation / Prerequisites

- Docker with BuildKit, and network access to github.com, huggingface.co and snapshot.debian.org
  when the images build.
- Harbor 0.27.0 (`uv tool install harbor`), `uv` and Python 3.12.
- No prebuilt image is needed: each task's two images build upstream's executor themselves, from
  the checksummed archive of the pinned commit.

## Troubleshooting

- **An image build fails at an `ADD --checksum` line:** Docker is not building with BuildKit,
  the host is unreachable, or GitHub now serves the archive of the pinned commit with other
  bytes (the digest is `UPSTREAM_ARCHIVE_SHA256` in `adapter.py`).
- **`the export through upstream's code failed`:** the generator runs upstream's code in a
  separate `uv` environment, and upstream's own error is printed above this line.
- **A reward of 0 with `grader_fault.txt` beside it:** the grader failed by itself; see
  `verifier/test-stdout.txt`.

## Citation

```bibtex
@inproceedings{segal2026trialagentbench,
  title     = {TrialAgentBench: Evaluating AI Agents for Clinical-Trial Analysis and Long-Horizon Drug-Development Decisions},
  author    = {Segal, Bradley and Bolton, William and Torr, Philip and Clifton, David and Clifton, Lei},
  booktitle = {Advances in Neural Information Processing Systems (NeurIPS), Evaluations and Datasets Track},
  year      = {2026}
}
```

## Authors & Contributions

This adapter is developed and maintained by Sanil Desai.

Issues and pull requests: the [Harbor adapters repository](https://github.com/harbor-index/adapters).
