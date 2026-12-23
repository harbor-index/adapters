# NextUnit-Bench → Harbor Adapter

## Overview

NextUnit-Bench evaluates LLM agents as modelers for prognostics and health management (PHM): given the development
units of one fold, an agent has two hours to deliver an executable predictor, which is then sealed and run offline on
held-out units it never saw. This adapter turns every fold of NextUnit-Bench v1.0 into one Harbor task.

- **Source benchmark**: NextUnit-Bench v1.0 ([JialingRichard/nextunit-bench](https://github.com/JialingRichard/nextunit-bench), commit `e5693a2`, benchmark manifest hash `839412c8…92f5ca`)
- **Paper**: [Moving Generality from Model to Modeler: LLM Agents for PHM on a Deployment-Style Benchmark](https://arxiv.org/abs/2611.25252) (arXiv:2611.25252)
- **Domain**: prognostics and health management; time-series regression, classification and anomaly detection on bearings, batteries, turbofan engines, wind turbines, process plants and more
- **Task count**: 52 tasks (the 58 folds of the 24 datasets except CFRP's 3 folds, whose official archive no longer matches the checksum NextUnit-Bench records, and MATWI's 3 folds, whose only download route now redirects to a KU Leuven sign-in; `--include-blocked` still generates them)
- **Reward**: the benchmark's fold score `S = 100·max(0, 1 − E/B)` divided by 100, where `E` is the fold loss and `B` the frozen baseline loss; the benchmark's aggregates S24 and S_noshortcut are computed from a Harbor job by `scripts/nextunit_results.py`

## What is NextUnit-Bench?

NextUnit-Bench (Zhenling Chen, Zhiguo Zeng and Anne Barros; CentraleSupélec, Université Paris-Saclay) asks whether generality in PHM should reside
in a model or in the agent that builds a model for each new machine. It covers 24 public PHM datasets split into 58
folds that hold out units (or, for CWRU, SEU and HSF15, operating conditions). For each fold the agent sees the
task description and physical information (in Chinese, as in the paper), the development units with their labels,
and two compute tools; it must deliver `artifact.py` with `predict(input_directory, output_file)` plus
`resources.json` in `/workspace`. The evaluator then runs the sealed artifact on each hidden unit in a fresh offline
process (stream tasks receive one chunk at a time) and scores it with the task's metric (accuracy, balanced accuracy,
MAE, RMSE, ROC-AUC or average precision). Per fold, `E` is the loss (one minus the metric for score metrics) and
`S = 100·max(0, 1 − E/B)`; S24 averages folds within a dataset, then datasets with equal weight, with a 95% bootstrap
interval over datasets; S_noshortcut leaves out AHU21, THREEW and CARE. The paper reports frontier agents between
S24 ≈ 31 and 43, ahead of AutoML.

## Adapter Features

- **One task per fold, from the benchmark's own definition.** Task names are `nextunit-bench/<dataset>-fold-<k>`
  (e.g. `nextunit-bench/cmapss-fold-1`). The adapter reads `nextunit/benchmark/` from a checkout pinned to v1.0 and
  refuses any other commit or manifest hash.
- **The paper's prompt and files.** `instruction.md` is the paper's initial prompt byte for byte; `/workspace`
  holds the paper's `task.md`, `info.md` and `development/entity_XXXX/{inputs,labels.csv}`, written by the benchmark's
  `export-dev`, at the paths the original runner used, with write permission removed (upstream mounts them read-only;
  commands here run as root, so this is advisory). The texts are unchanged, so they describe the paper's compute
  (a shared GPU, a 16 GiB pool, a smoke check); see *Deviations* for what a Harbor trial provides.
- **The paper's compute tools.** Each task declares an MCP server `compute` serving `run_command` and
  `run_light_command` with the upstream tool descriptions and schemas (the upstream `compute_mcp.py` is copied into
  the image with only its module docstring removed and serves the MCP framing; requests are validated by the upstream
  rules). Commands run one at
  a time in `/workspace` with the sandbox's environment (no agent credentials), the requested thread count, a fresh
  private HOME and TMPDIR, and cancellation and clean-up as upstream. The server and the upstream file live in
  `/opt/compute-tools`; nothing the adapter adds to the agent's image names the benchmark (the runtime lock is
  installed without its comment lines), which `tests/test_adapter.py` checks for every generated task.
- **Hidden data never enter the agent's container.** The verifier is a Harbor *separate* verifier environment
  (`tests/Dockerfile`): only that image holds the fold's hidden units and labels. Harbor collects the agent's
  `/workspace` (without the development view) as an artifact and hands it to the verifier.
- **The fixed evaluator, called, not re-implemented.** The verifier builds and seals the submission as the original
  runner does (workspace copy, artifact-specification check, the dataset's `info.md` added, file hashes recorded),
  runs `nextunit.eval.evaluator.evaluate` on the hidden units and scores the fold with
  `nextunit.eval.score.score_fold`, exactly as the original runner's deployment phase. The predictor runs in the
  upstream bubblewrap sandbox when the container allows it; otherwise as an unprivileged user without a home directory
  that cannot read the labels or write outside the temporary directories, with the same paths and environment, in a
  verifier that has no network; before each hidden unit the user's processes and every file it owns are removed
  (see *Predictor sandbox* below for how this was tested).
- **No redistributed data.** Both images download the raw files from the routes the benchmark records (official
  source first, the PHMD mirror where it is the only route), check every raw file against the shipped SHA-256 list,
  run the benchmark's converter and verify every prepared file against the shipped checksums before use. A build
  fails rather than produce different data.
- **Exact oracle check.** The oracle is the benchmark's constant predictor delivered as an artifact. Its loss on each
  fold must equal the shipped reference value (`reference_scores.csv`, predictor `constant`) to a relative tolerance of
  1e-12, the benchmark's own self-check criterion; `scripts/nextunit_results.py check-oracle` verifies a whole job:
  every fold the job requested (from its `lock.json`, or `--folds`/`--all`) must have one scored trial that matches,
  so a missing fold, a verifier error or an unresolved retry fails the check.
- **Benchmark-native reporting.** `scripts/nextunit_results.py score JOB_DIR` collects each trial's `E` and status and
  runs the benchmark's scoring to report S per fold, S24 and S_noshortcut with their bootstrap intervals.
- **Runtime variants.** `--runtime-variant cpu` (default) installs the paper's 208-package runtime with the CPU build
  of PyTorch 2.11.0 (same versions; the 19 CUDA-only packages left out); `--runtime-variant cuda` uses the upstream lock
  verbatim for GPU hosts.
- **Agent network.** `--agent-network allowlist` (default) lets the agent reach only the Python package indexes
  (`pypi.org`, `files.pythonhosted.org`, `download.pytorch.org`) and the model API host (Harbor adds the host it
  resolves for the agent; a base URL set only in a native OpenCode config needs `extra_allowed_hosts`, as in the
  parity block of `run_nextunit-bench.yaml`). `--agent-network public` gives the whole internet, as upstream.

## Generated Task Structure

```
datasets/nextunit-bench/
├── cmapss-fold-1/
│   ├── task.toml                      # agent: 2 h, 4 CPUs, 10 GiB, allowlisted network; verifier: separate, no network
│   ├── instruction.md                 # the paper's initial prompt
│   ├── environment/                   # agent image
│   │   ├── Dockerfile                 # runtime + /workspace/{task.md,info.md,development/}
│   │   ├── tools/compute_mcp_local.py   # run_command / run_light_command (MCP server "compute")
│   │   ├── tools/relink_workspace.py    # collect hook: absolute links into /workspace made relative
│   │   ├── tools/strip_docstring.py     # build step: drops the module docstring of the upstream compute_mcp.py
│   │   ├── runtime.lock               # the predictors' runtime (paper lock, CPU PyTorch by default)
│   │   └── tools.lock                 # the converters' environment (runtime + runtime/tools.lock)
│   ├── solution/
│   │   ├── solve.sh                   # oracle: the benchmark's constant predictor as an artifact
│   │   └── constant_artifact.py       # upstream nextunit/selfcheck/constant_artifact/artifact.py
│   └── tests/                         # verifier image (Harbor separate verifier)
│       ├── Dockerfile                 # runtime + pinned evaluator + this fold's hidden units
│       ├── test.sh
│       ├── evaluate_submission.py     # submission, seal, evaluate, score (calls the pinned NextUnit-Bench code)
│       ├── runtime.lock
│       └── tools.lock
└── ...                                # 52 task directories
```

Adapter code layout:

```
src/nextunit-bench/
├── README.md
├── adapter_metadata.json
├── parity_experiment.json
├── parity_task_ids.txt                # the parity subset (--split parity)
├── pyproject.toml
├── run_nextunit-bench.yaml            # oracle by default; parity and other agents commented
├── scripts/nextunit_results.py        # S24 / S_noshortcut from a job; exact oracle check
├── tests/test_adapter.py              # checks of the generated task set and the results script
└── src/nextunit_bench/
    ├── adapter.py
    ├── main.py
    └── task-template/
        ├── task.toml
        ├── common_stages.Dockerfile   # stages shared by the agent and verifier images
        ├── instruction.md             # {{INITIAL_PROMPT}}: the paper's prompt, inserted verbatim
        ├── environment/{Dockerfile,tools/compute_mcp_local.py,tools/relink_workspace.py,tools/strip_docstring.py}
        ├── solution/solve.sh
        └── tests/{Dockerfile,test.sh,evaluate_submission.py}
```

## Run Evaluation / Harness

### Running with Datasets Registry

```bash
# Oracle (the constant predictor); then check every fold against the shipped reference
harbor run -d nextunit-bench/nextunit-bench
python src/nextunit-bench/scripts/nextunit_results.py check-oracle jobs/<job>    # add --all for a registry run

# An agent and model; then the benchmark's aggregates
harbor run -d nextunit-bench/nextunit-bench -a <agent_name> -m "<model_name>"
uv run --no-project --with numpy --with pandas python src/nextunit-bench/scripts/nextunit_results.py score jobs/<job>
```

### Using Job Configurations

```bash
# From the adapters repository root; oracle by default, parity agent configuration commented in the file
harbor run -c src/nextunit-bench/run_nextunit-bench.yaml
harbor run -p datasets/nextunit-bench -a <agent_name> -m "<model_name>"
```

### Running Individual Trials

```bash
harbor trial start -p datasets/nextunit-bench/cmapss-fold-1                       # oracle
harbor trial start -p datasets/nextunit-bench/cmapss-fold-1 -a <agent_name> -m "<model_name>"
```

Several trials of one fold (retries, reruns) are resolved by `--attempt error|first|latest|rerun` (default `error`:
each fold must have exactly one trial; `first`/`latest` order trials by Harbor's `started_at`; `rerun` drops trials
that ended in an infrastructure failure and requires exactly one remaining).

Each trial's `verifier/metrics.json` holds `E`, `B`, `S`, `D`, the status, any error, the sandbox mode and timings;
`verifier/reward.json` holds `{"reward": S/100}`.

## Usage: Create Task Directories

```bash
cd src/nextunit-bench
uv run nextunit-bench --output-dir ../../datasets/nextunit-bench                 # 52 folds (CFRP, MATWI left out)
uv run nextunit-bench --output-dir ../../datasets/nextunit-bench --split parity  # the 5 parity folds
uv run nextunit-bench --task-ids cmapss-fold-1 cwru-fold-2 --overwrite
uv run nextunit-bench --datasets CMAPSS CWRU --limit 3
uv run nextunit-bench --runtime-variant cuda                                     # exact upstream lock, GPU hosts
uv run nextunit-bench --agent-network public                                     # whole internet, as upstream
uv run nextunit-bench --nextunit-repo /path/to/nextunit-bench                    # use a local v1.0 checkout
```

The adapter clones NextUnit-Bench into a temporary cache at the pinned commit unless `--nextunit-repo` is given (a git
checkout at that commit; other directories are refused). Existing task directories are kept unless `--overwrite` is
given; the command lists them as kept.

## Comparison with Original Benchmark (Parity)

| Agent | Model | Metric | Runs | Dataset Size | Original (mean ± SEM) | Harbor (mean ± SEM) |
|-------|-------|--------|------|--------------|-----------------------|---------------------|
| opencode@1.19.0 (runner settings) | deepseek-v4.1-flash | mean fold S (parity subset) | 3 | 5 (9.6%) | 43.43 ± 4.92 | 44.90 ± 4.59 |

Per-run means: original 42.05, 52.56, 35.68; Harbor 41.88, 38.90, 53.91. The run ranges overlap (35.7–52.6 and
38.9–53.9). Fold scores vary strongly between runs of the same side (PHME20 from 0 to 69), so 3 runs resolve
differences of about 10 points, not less.

| Fold | Original S (runs 1–3) | Harbor S (runs 1–3) |
|------|-----------------------|---------------------|
| cmapss-fold-1 (RMSE) | 34.76, 16.48, 0.00 (timeout) | 35.95, 0.00 (timeout), 25.58 |
| cwru-fold-1 (accuracy) | 100.00, 100.00, 100.00 | 98.78, 100.00, 100.00 |
| nb1-fold-1 (stream) | 17.31, 61.35, 51.76 | 67.84, 64.37, 58.81 |
| phme20-fold-1 (stream) | 35.84, 66.98, 0.00 (smoke check failed) | 0.00 (invalid output), 0.00 (invalid output), 69.46 |
| calce-fold-1 (stream) | 22.35, 18.00, 26.64 | 6.85, 30.13, 15.72 |

**Links.** Original benchmark: [JialingRichard/nextunit-bench](https://github.com/JialingRichard/nextunit-bench/tree/e5693a21b23ce681f3b7d8a32c299d65a5fcaf87);
original side as run: [olivia3395/nextunit-bench@ac08915](https://github.com/olivia3395/nextunit-bench/tree/ac08915c912090b412be0887e73223dfae4b4752);
adapter PR: [harbor-index/adapters#118](https://github.com/harbor-index/adapters/pull/118);
dataset PR: [harbor-framework/harbor-datasets#397](https://github.com/harbor-framework/harbor-datasets/pull/397);
parity results: [harborframework/parity-experiments#393](https://huggingface.co/datasets/harborframework/parity-experiments/discussions/393)
(files in a [public mirror](https://huggingface.co/datasets/yuyaow/nextunit-bench-parity-experiments/tree/885c1a6ade162cd0a4e2f4cdda8b3cbed0f490e4/adapters/nextunit-bench),
as the shared dataset is over the Hub file limit).

**Setup.**

- *Subset.* Fold 1 of CMAPSS, CWRU, NB1, PHME20 and CALCE (`parity_task_ids.txt`): turbofan engines,
  bearings, two battery datasets and a filtration system; batch and stream tasks.
- *Both sides.* Daytona sandboxes with 4 CPUs and 10 GiB; OpenCode 1.19.0; `deepseek-v4.1-flash` through the parity
  API with the runner's `compatible` provider (`@ai-sdk/openai-compatible`), the runner's model block, reasoning
  variant `max`, its OpenCode environment, own tools denied and `compute_*` allowed; two hours for the agent; agent
  network limited to the task allowlist (pypi.org, files.pythonhosted.org, download.pytorch.org) plus the API host.
- *Original side.* The upstream runner (`python -m nextunit.runner run`, pool 4 CPUs / 8 GiB / 0 GPUs) with one switch
  that ends a trajectory after the first OpenCode turn, as Harbor gives one turn: a failed submission or smoke check
  scores S = 0 instead of re-prompting. The sandbox has no systemd, so `systemd-run --user --scope` is replaced by a
  shim that applies the same CPU, memory, swap and task limits through cgroup v2; the runner's bubblewrap sandboxes
  are unchanged.
- *Harbor side.* Stock Harbor OpenCode (Harbor 0.29.0, Daytona environment) with the same OpenCode configuration as
  `agents[].kwargs.opencode_config` and the API host as `extra_allowed_hosts`.
- *Scoring.* The mean of the per-fold S over the 5 folds per run; mean ± sample SEM over 3 runs. Agent failures
  (development timeout, invalid artifact, failed smoke check, failed deployment) score S = 0 on both sides, as
  upstream scores them. Every trial is counted; none was rerun, and none ended in an infrastructure failure. Harbor:
  `scripts/nextunit_results.py score`; original: `score-runner`.

**Oracle.** The oracle is the benchmark's constant predictor, so its reward is the constant's `S / 100` (mostly 0),
not 1.0; the check is that its loss `E` equals the shipped reference (`reference_scores.csv`, predictor `constant`) to
a relative tolerance of 1e-12 on every fold (`scripts/nextunit_results.py check-oracle`).

Every run below is on local Docker (arm64) unless marked Daytona. Revisions are adapter commits; the verifier changed at `fffd342`
(isolation: `lock_down`, `remove_user_files`, the per-unit reset) and at `64725b1` (hand-off error, 10 GiB).

| Revision | Harbor | Folds exact | Folds |
|---|---|---|---|
| `64725b1` (current task files; later commits leave the generated tasks unchanged) | 0.29.0 | 33 | all folds of AHU21, BACKBLAZE, CALCE, CMAPSS, CWRU, HSF15, IMS, NB1, PHME20, PRONOSTIA, SCANIA, SEU, THREEW |
| `64725b1` (Daytona) | 0.29.0 | 19 | all folds of CARE, NB14, PHM10, PUBD16, XJTU-SY; fold 1 of MATR, MIMII DUE, NCMAPSS, TEP |
| `fffd342` | 0.28.0 | 6 | fold 1 of AHU21, CALCE, CMAPSS, CWRU, PHME20; NB1 fold 1 inside the leak probe |
| `32a1166` (before isolation) | 0.28.0 | 30 | all folds of AHU21, BACKBLAZE, CALCE, CMAPSS, CWRU, HSF15, IMS, NB1, PHME20, PRONOSTIA, SCANIA, SEU |
| 12-15 working copy (before isolation) | 0.28.0 | 12 | all folds of CARE, NB14, PHM10, THREEW |

- *`64725b1`:* three jobs (the first two were stopped by a disk guard and their unfinished folds rerun in the
  next job). `check-oracle --attempt latest` reports `all_match: true` on each job; together they cover the 33 folds
  that fit on this machine, every trial in the `unprivileged-user` sandbox, with a largest relative difference of
  1.9e-16 from the reference.
- *`64725b1` on Daytona (19 folds):* the folds that did not fit on this machine ran on Daytona (`environment.type:
  daytona`, oracle agent), each `E` equal to the reference. This Daytona account allows at most 30 GB of disk per sandbox,
  so for PUBD16 and XJTU-SY (requests of 31-35 GB) the run used a copy of the task with `storage_mb = 30720`; the generated task
  files keep the larger request. With the 33 local folds, all 52 folds in the dataset are exact.
- *Earlier revisions:* checked with the earlier `check-oracle`, which skipped trials without a score. Under the strict
  check, the AHU21 fold 1 trial at `fffd342` counts as unresolved (Harbor recorded `CancelledError` after the
  verifier had written `E`); AHU21 fold 1 is exact at `64725b1`.
- *CFRP (3 folds) does not build and is not in the dataset:* the upstream `NASA_2_Composites.zip` no longer matches
  the size and SHA-256 that NextUnit-Bench records, so the benchmark's fetch step rejects it.
- *MATWI (3 folds) does not build and is not in the dataset:* its only route, the KU Leuven RDR datafile URLs
  recorded in NextUnit-Bench's `sources.json`, now redirects to a KU Leuven sign-in page, so the fetch step fails
  (checked 2026-12-19).

Controls at `32a1166` (CMAPSS fold 1 and NB1 fold 1): the `nop` agent scores `NO_VALID_SUBMISSION` (reward 0; its
`metrics.json` reports the validation error "`artifact.py` missing from the submission root"), and an empty
submission (empty `artifact.py`, `{}` resources) scores `DEPLOYMENT_EVALUATION_FAILED` (reward 0). At this head,
`tests/test_adapter.py` runs the verifier on the host for both hand-off cases: a missing `/workspace` exits without a
reward (`HandOffError`); an empty one scores `NO_VALID_SUBMISSION` with the same validation error.

Reproduction:

```bash
# Harbor side: uncomment the opencode block in run_nextunit-bench.yaml (OPENAI_API_KEY set on the host)
uv run --project src/nextunit-bench nextunit-bench --split parity --output-dir datasets/nextunit-bench-parity
harbor run -c src/nextunit-bench/run_nextunit-bench.yaml -p datasets/nextunit-bench-parity
uv run --no-project --with numpy --with pandas python src/nextunit-bench/scripts/nextunit_results.py score jobs/<job>

# Original side (NextUnit-Bench v1.0 checkout, data built per FIELD_MANUAL.md chapter 1), with the single-turn
# switch (NEXTUNIT_SINGLE_TURN=1) and the model served through NEXTUNIT_API_BASE (the runner's "compatible" provider)
python -m nextunit.runner run --config RUN.json --dataset CMAPSS --fold 1   # one line per parity fold
uv run --no-project --with numpy --with pandas python src/nextunit-bench/scripts/nextunit_results.py score-runner <runs> \
  --folds cmapss-fold-1 cwru-fold-1 nb1-fold-1 phme20-fold-1 calce-fold-1 --label r2
```

`--label` is the runner's `label` from `RUN.json`. Runs 2 and 3 used `r2` and `r3` for every fold. Run 1 used `pilot`
for CMAPSS and `r1` for the other four, so it is scored with `--label r1 --label CMAPSS=pilot`. On the published
records this gives the run means in `parity_experiment.json`: 42.05, 52.56 and 35.68. A completed fold whose `S` is
missing or not a finite number stops the command with an error, and a failed fold counts as 0.

## Notes & Caveats

- **Data licenses.** The datasets keep their original licenses (see upstream `docs/datasets.md`); Paderborn (PUBD16)
  and MIMII DUE are non-commercial, MATWI, CARE and MIMII DUE share-alike. Images download the data at build time;
  pushing built images to a public registry redistributes the data. Where the PHMD mirror is used (PHME20, PHM10,
  CALCE, and the manual-route datasets PUBD16, XJTU-SY, IMS), cite the original publisher and PHMD (upstream
  FIELD_MANUAL.md 1.4).
- **Build resources.** Images are built per fold. Downloads range from 12 MB (CMAPSS) to 17.7 GiB (MATWI, now
  blocked); TEP's converter peaks at 15.4 GiB of memory; prepared data reach 16.4 GiB (MATWI). Each image also holds
  the runtime (about 6.5 GB with CPU PyTorch), and the development view in the agent image and the hidden units in the
  verifier image together hold one dataset's prepared data. Folds of one dataset share all build layers up to the
  fold-specific step. Across all datasets the raw downloads total about 82 GiB and the prepared data about 83 GiB, so
  a full run needs the runtime once plus, per dataset, its prepared data in two images; the wall time of a full build
  was not measured. Builds re-download from the upstream hosts (host changes already block CFRP and MATWI), so a
  backend with a persistent build cache (local Docker) is the practical one. The dataset licenses (above) rule out
  publishing prebuilt images, so every user builds them.
- **Deviations from the original runner, and why.**
  - *No GPU, smaller pool, no smoke check.* The default runtime uses CPU PyTorch and tasks request no GPU; the paper's
    pool had a 22 GiB GPU, 8 CPUs and 16 GiB shared by trajectories, with 4 CPUs and 8 GiB per trajectory. `task.md`
    and the tool descriptions keep the paper's wording (GPU visible by default, the 16 GiB pool, a smoke check);
    here `gpu=true` runs without a GPU, the container's 4 CPUs and 10 GiB are the whole pool: the advertised 8 GiB
    for commands plus the 2 GiB that upstream gives the OpenCode process in its own scope, without a partition between
    the two; and there is no smoke check (see *Repair loop*). Use `--runtime-variant cuda` and
    add GPUs to `task.toml` to restore the GPU.
  - *Compute isolation.* The original broker runs every command in its own bubblewrap sandbox under systemd cgroup
    limits; here commands share the agent's container and file system (a file written to a literal `/tmp` path
    survives the command; HOME and TMPDIR are fresh per command, as upstream). Per-command CPU and memory caps use
    cgroup v2 when the container allows it; Docker usually does not, and then commands are pinned to the requested
    number of cores and memory is bounded only by the container's 10 GiB. When a command ends, times out or is
    cancelled, every process it started is killed: the server is a child subreaper, so processes that daemonize,
    change session or clear their environment are found too, as the original broker's cgroup kill does.
  - *Budget clock.* The original two hours exclude time spent queueing for shared compute and resume after provider
    stalls (at most twice); a Harbor trial has its own container, so the agent timeout is a plain 7,200 s. Upstream
    a trajectory that runs out of time fails (DEVELOPMENT_WALL_TIMEOUT, S = 0); Harbor still scores the workspace it
    collects. Harbor's mean reward therefore includes timed-out trials, while `scripts/nextunit_results.py score`
    counts them as failed, as upstream (`--keep-timed-out` keeps Harbor's scores).
  - *Repair loop.* When an agent ended its turn, the original runner smoke-checked the workspace on the first
    development unit and returned failures to the agent while budget remained. Harbor runs the agent once and scores
    what it leaves: an invalid submission scores S = 0, as a trajectory that never passed the smoke check does
    upstream, and a submission that would fail the smoke check but runs on the hidden units is scored. In a
    controlled test, OpenCode 1.19.0 with DeepSeek V4.1 Flash, given the upstream check's error, fixed a broken
    output ID in one turn (PHME20, CMAPSS). Exposing the same development check inside the agent image is left for a
    follow-up.
  - *Predictor sandbox.* Container runtimes usually forbid the namespaces bubblewrap needs; the verifier then runs the
    predictor as an unprivileged user with the sandbox's paths and environment. `metrics.json` records which mode ran.
    The verifier container has no network from start-up, `/logs/verifier` is closed to the predictor user, and files
    there that the verifier did not write are deleted before the reward is written. The predictor user has no home
    directory. After the submission is copied, the collected `/workspace` is closed (root, mode 700) and write
    permission for the predictor is removed from every other world- or group-writable path outside `/tmp`,
    `/var/tmp`, `/dev/shm` and `/run/lock`. Before each hidden unit (a fresh sandbox upstream), every process of the
    predictor user is killed, every file it owns anywhere on the container's file systems and its System V IPC
    objects are deleted, the previous unit's paths are closed, and the sealed artifact is root-owned and not writable.
    Since the predictor is not the files' owner here, the submission is made readable by all users (owner-only modes
    from `mkstemp` would otherwise fail). Upstream caps the predictor at 8 GiB and runs the evaluator outside that cap;
    here the predictor and the evaluator share the verifier's 10 GiB.
    *Leak probe (2026-12-17, NB1 fold 1, a stream task with 12 hidden units):* the artifact wraps the constant
    predictor; on every chunk it searches the whole file system for markers of earlier units and for their live
    processes, tries the labels, `/tests`, the network (HTTP reply required) and the reward file, then writes a marker
    into every directory it can write to and leaves a daemon. On the isolation code (before a last change that also
    locks the mount points themselves, such as `/dev/mqueue`), it found nothing, and the fold's loss equals the
    reference. The predictor could write only to `/tmp`, `/var/tmp`, `/dev/shm`, `/run/lock` and its per-unit HOME.
    Positive controls: with the reset and lockdown disabled, the probe reports `/tmp`, `/var/tmp`, `/run/lock`,
    `/dev/shm`, `/dev/mqueue`, `/logs/artifacts`, `/workspace` and a live daemon of an earlier unit; with the previous
    evaluator (home directory, reset of the temporary directories only), it reports `/home/nextunit-predictor`,
    `/dev/mqueue`, `/logs/artifacts` and `/workspace`.
  - *Artifact-caused evaluator errors.* An exception that the artifact provokes inside the evaluator and that the
    original runner does not catch (e.g. malformed worker output) would stop the original run without a score; here
    it scores S = 0 with `uncaught_upstream` set in `metrics.json`, so that Harbor does not drop the trial.
  - *Submission links.* The original runner rewrites absolute links into the workspace as relative ones when it copies
    the submission; Harbor's artifact transfer drops absolute links, so a `[[verifier.collect]]` hook does the same
    rewrite in the agent's container before collection. Links that point outside the workspace, which the artifact
    specification rejects upstream, are dropped by Harbor's transfer instead.
  - *Artifact hand-off.* Harbor re-creates the collected `/workspace` in the verifier even when it is empty, so an
    agent that leaves nothing scores `NO_VALID_SUBMISSION` (S = 0). The verifier image has no `/workspace` of its own:
    when it is missing, the hand-off failed, and the verifier exits without a reward (an infrastructure error).
    When the download itself fails, Harbor keeps the empty host directory, so the verifier cannot tell this case from
    an empty submission; Harbor records `status: "failed"` for `/workspace` in the trial's `artifacts/manifest.json`,
    and the results script counts such a trial as an infrastructure failure (`failed` or `skipped`; `ok` and `empty`
    are scored). No parity or oracle trial that was scored hit this path.
- **Internet during development.** Upstream (KNOWN_ISSUES.md D3, FIELD_MANUAL.md 3.4) gives the agent public network
  access to install packages and read documentation, and forbids using the public datasets and the benchmark
  repository (extra samples, labels, splits) by a rule in `task.md`, not by a filter. With public access an agent
  could download a dataset and rebuild the hidden labels. The default here is therefore an allowlist (package
  indexes and the model API host), which keeps package installation and blocks dataset hosts and documentation
  sites; `--agent-network public` restores the original setting. Deployment is offline in both cases: the verifier
  container has no network. Agents recognize most datasets from the task documentation (D4). With the allowlist,
  `task.md` still tells the agent it may use the internet for documentation and pretrained models; documentation
  sites and model hubs are blocked, and parity covers the network setting of the registered dataset. Every command the agent runs through the compute tools is
  logged by the compute server under `/logs/agent/compute/`, which Harbor keeps with the trial.
- **Known benchmark properties** (upstream KNOWN_ISSUES.md): AHU21, THREEW and CARE carry shortcuts kept on purpose
  (always report S_noshortcut beside S24); on some folds `B` is weaker than a constant (a constant scores S24 = 3.9);
  the paper's own GPU-trained CNN half of `B` is frozen, never recomputed.
- **Reward aggregation.** Harbor's mean reward is the mean of S/100 over the trials run; the benchmark's S24 weights
  datasets equally, so use `scripts/nextunit_results.py score` for the benchmark's number.

## Installation / Prerequisites

- Docker, and Harbor (`uv tool install harbor`) at a version with separate verifier environments and task-level MCP
  servers (developed with Harbor 0.28.0; the oracle at the current head ran on 0.29.0).
- Python 3.11+ and `uv` for the adapter.
- Disk for the images of the folds you run (see Build resources); 20 GiB of memory to build TEP.
- API keys for the agent's model.

## Troubleshooting

- *A build stops at `verify-raw` or `verify`.* A download differs from the recorded hash or a route has moved. The
  build deliberately fails; re-run later, or report the route upstream. Never edit raw or prepared files.
- *A build is slow.* Some official servers are slow (HSF15 from UCI ran at about 10 kB/s upstream); raise
  `--environment-build-timeout-multiplier`.
- *`metrics.json` has no `S` and the trial errored.* An infrastructure error in the verifier (not a failed fold); its
  `traceback` field says where. `HandOffError` means Harbor did not hand the agent's `/workspace` to the verifier.
  `nextunit_results.py` reports such folds as unresolved; rerun them (`--attempt rerun` selects the rerun).
- *The oracle check reports a mismatch.* Check `sandbox` and the `evaluator.error` field of that fold's
  `metrics.json`; a mismatch means the adaptation changed the data or the evaluation.

## Citation

```bibtex
@article{chen2026nextunit,
  title   = {Moving Generality from Model to Modeler: LLM Agents for PHM on a Deployment-Style Benchmark},
  author  = {Chen, Zhenling and Zeng, Zhiguo and Barros, Anne},
  journal = {arXiv preprint arXiv:2611.25252},
  year    = {2026}
}
```

Cite the original datasets as listed in upstream `docs/datasets.md` and `docs/datasets.bib`.

## Authors & Contributions

This adapter is developed and maintained by [Yuyao Wang](mailto:yuyaow@bu.edu).

Issues and contributions: open an issue or pull request in [harbor-index/adapters](https://github.com/harbor-index/adapters).
